#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
並行批改系統核心組件
提供動態模型偵測、並行處理、配置管理等功能
"""

import os
import json
import time
import requests
import openai
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional, Callable
from dataclasses import dataclass

# 嘗試導入 tqdm，如果不可用則使用降級方案
try:
    from tqdm import tqdm
    TQDM_AVAILABLE = True
except ImportError:
    TQDM_AVAILABLE = False
    # 降級方案：建立簡單的假 tqdm 類別
    class tqdm:
        def __init__(self, iterable=None, total=None, desc=None, **kwargs):
            self.iterable = iterable
            self.total = total or (len(iterable) if iterable else 0)
            self.desc = desc
            self.current = 0
            
        def __iter__(self):
            if self.iterable:
                for item in self.iterable:
                    yield item
                    self.update(1)
            
        def __enter__(self):
            return self
            
        def __exit__(self, *args):
            pass
            
        def update(self, n=1):
            self.current += n
            if self.total > 0:
                progress = (self.current / self.total) * 100
                print(f"\r{self.desc}: [{self.current}/{self.total}] {progress:.1f}%", end='', flush=True)
                
        def set_description(self, desc):
            self.desc = desc


@dataclass
class ModelEndpoint:
    """模型端點資訊"""
    url: str
    model: str
    active: bool = True
    response_time: float = 0.0
    error_count: int = 0


class ConfigManager:
    """配置管理器"""
    
    def __init__(self, config_path: str = "config.json"):
        self.config_path = config_path
        self.config = self.load_config()
    
    def load_config(self) -> Dict[str, Any]:
        """載入配置文件"""
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            print(f"⚠️  配置文件 {self.config_path} 不存在，使用預設配置")
            return self._get_default_config()
        except json.JSONDecodeError as e:
            print(f"❌ 配置文件格式錯誤：{e}")
            return self._get_default_config()
    
    def save_config(self) -> None:
        """儲存配置文件"""
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"❌ 儲存配置文件失敗：{e}")
    
    def _get_default_config(self) -> Dict[str, Any]:
        """預設配置"""
        return {
            "models": {
                "auto_detect": True,
                "base_model_name": "deepseek-r1-0528-qwen3-8b-mlx",
                "scan_ports": [1234, 1235, 1236, 1237, 1238, 1239, 1240],
                "detection_timeout": 10,
                "endpoints": [
                    {
                        "url": "http://localhost:1234/v1",
                        "model": "deepseek-r1-0528-qwen3-8b-mlx",
                        "active": True
                    }
                ]
            },
            "parallel": {
                "max_workers": 4,
                "timeout_seconds": 60,
                "retry_attempts": 2,
                "enable_parallel": True
            },
            "logging": {
                "show_progress": True,
                "show_model_stats": True,
                "verbose": False
            },
            "progress_bar": {
                "enabled": True,
                "show_detailed_progress": True,
                "bar_format": "{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}]",
                "ascii": False,
                "position": 0,
                "leave": True
            }
        }
    
    def get_model_config(self) -> Dict[str, Any]:
        """取得模型配置"""
        return self.config.get("models", {})
    
    def get_parallel_config(self) -> Dict[str, Any]:
        """取得並行配置"""
        return self.config.get("parallel", {})
    
    def get_logging_config(self) -> Dict[str, Any]:
        """取得日誌配置"""
        return self.config.get("logging", {})
    
    def get_progress_bar_config(self) -> Dict[str, Any]:
        """取得進度條配置"""
        return self.config.get("progress_bar", {})


class ModelDetector:
    """模型偵測器 - 動態發現可用的LMStudio模型實例"""
    
    def __init__(self, config_manager: ConfigManager):
        self.config_manager = config_manager
        self.model_config = config_manager.get_model_config()
        self.logging_config = config_manager.get_logging_config()
        self.base_model_name = self.model_config.get("base_model_name", "deepseek-r1-0528-qwen3-8b-mlx")
        self.scan_ports = self.model_config.get("scan_ports", [1234])
        self.timeout = self.model_config.get("detection_timeout", 10)  # 可配置的偵測超時秒數
        self.verbose = self.logging_config.get("verbose", False)
    
    def _is_model_match(self, model_name: str, target_name: str) -> bool:
        """智慧模型名稱匹配邏輯"""
        if not model_name or not target_name:
            return False
        
        model_name_lower = model_name.lower()
        target_name_lower = target_name.lower()
        
        # 1. 完全匹配
        if model_name_lower == target_name_lower:
            return True
        
        # 2. 基本包含匹配
        if target_name_lower in model_name_lower:
            return True
        
        # 3. 處理帶數字後綴的情況 (如 model:2, model:3)
        if ':' in model_name_lower:
            base_model = model_name_lower.split(':')[0]
            if base_model == target_name_lower:
                return True
        
        # 4. 處理版本號的情況 (如 model-v2, model_v3)
        import re
        # 移除常見的版本後綴進行比較
        model_base = re.sub(r'[-_]?v?\d+$', '', model_name_lower)
        target_base = re.sub(r'[-_]?v?\d+$', '', target_name_lower)
        if model_base == target_base and model_base:
            return True
        
        # 5. 靈活的部分匹配（檢查主要組件）
        model_parts = set(re.split(r'[-_:.]', model_name_lower))
        target_parts = set(re.split(r'[-_:.]', target_name_lower))
        
        # 如果目標名稱的所有主要部分都在模型名稱中找到
        significant_parts = [part for part in target_parts if len(part) > 2]  # 忽略太短的部分
        if significant_parts and all(
            any(part in model_part for model_part in model_parts) 
            for part in significant_parts
        ):
            return True
        
        return False
    
    def detect_available_models(self) -> List[ModelEndpoint]:
        """偵測所有可用的模型端點"""
        print("🔍 開始偵測可用的AI模型...")
        print(f"🎯 目標模型: {self.base_model_name}")
        print(f"⏱️ 超時設定: {self.timeout} 秒")
        print(f"🔧 掃描端口: {self.scan_ports}")
        if self.verbose:
            print(f"📊 詳細模式: 已啟用")
        
        available_endpoints = []
        
        # 1. 檢查配置文件中的端點
        print("\n📋 步驟1: 檢查配置文件中的端點...")
        configured_endpoints = self._check_configured_endpoints()
        if configured_endpoints:
            print(f"✅ 從配置文件找到 {len(configured_endpoints)} 個端點")
            for ep in configured_endpoints:
                print(f"   - {ep.url} ({ep.model})")
        else:
            print("ℹ️ 配置文件中沒有預設端點")
        available_endpoints.extend(configured_endpoints)
        
        # 2. 如果開啟自動偵測，掃描端口
        if self.model_config.get("auto_detect", True):
            print("\n🔍 步驟2: 自動掃描端口...")
            discovered_endpoints = self._scan_ports_for_models()
            # 避免重複 (使用 URL + 模型名稱組合作為唯一標識)
            new_endpoints = []
            for endpoint in discovered_endpoints:
                # 檢查是否已存在相同URL和模型的組合
                is_duplicate = any(
                    ep.url == endpoint.url and ep.model == endpoint.model 
                    for ep in available_endpoints
                )
                if not is_duplicate:
                    available_endpoints.append(endpoint)
                    new_endpoints.append(endpoint)
                    if self.verbose:
                        print(f"      + 新增端點: {endpoint.url} - {endpoint.model}")
            
            if new_endpoints:
                print(f"✅ 新發現 {len(new_endpoints)} 個端點")
                for ep in new_endpoints:
                    print(f"   + {ep.url} ({ep.model})")
            else:
                print("ℹ️ 沒有發現新的端點")
        else:
            print("\n⏭️ 步驟2: 已跳過（自動偵測已停用）")
        
        # 3. 測試所有端點的可用性
        print(f"\n🧪 步驟3: 測試 {len(available_endpoints)} 個端點的可用性...")
        tested_endpoints = self._test_endpoints(available_endpoints)
        
        # 4. 更新配置文件
        self._update_config_with_detected_models(tested_endpoints)
        
        active_endpoints = [ep for ep in tested_endpoints if ep.active]
        
        if active_endpoints:
            print(f"✅ 找到 {len(active_endpoints)} 個可用的模型實例:")
            for i, endpoint in enumerate(active_endpoints, 1):
                print(f"   {i}. {endpoint.url} - {endpoint.model} (回應時間: {endpoint.response_time:.2f}s)")
        else:
            print("❌ 未找到任何可用的模型實例")
        
        return active_endpoints
    
    def _check_configured_endpoints(self) -> List[ModelEndpoint]:
        """檢查配置文件中的端點"""
        endpoints = []
        for endpoint_config in self.model_config.get("endpoints", []):
            endpoint = ModelEndpoint(
                url=endpoint_config["url"],
                model=endpoint_config["model"],
                active=endpoint_config.get("active", True)
            )
            endpoints.append(endpoint)
        return endpoints
    
    def _scan_ports_for_models(self) -> List[ModelEndpoint]:
        """掃描端口尋找模型實例"""
        discovered_endpoints = []
        
        for port in self.scan_ports:
            url = f"http://localhost:{port}/v1"
            models_url = f"{url}/models"
            
            if self.verbose:
                print(f"🔍 正在檢查端口 {port}: {url}")
            
            try:
                # 嘗試連接到模型API
                response = requests.get(models_url, timeout=self.timeout)
                
                if response.status_code == 200:
                    try:
                        models_data = response.json()
                        models = models_data.get("data", [])
                        
                        if self.verbose:
                            print(f"   📡 端口 {port} 回應正常，找到 {len(models)} 個模型")
                            for model in models:
                                print(f"      - {model.get('id', 'Unknown')}")
                        
                        # 尋找符合條件的模型
                        matched_models = []
                        for model in models:
                            model_name = model.get("id", "")
                            # 使用智慧匹配邏輯
                            if self._is_model_match(model_name, self.base_model_name):
                                endpoint = ModelEndpoint(
                                    url=url,
                                    model=model_name,
                                    active=True
                                )
                                discovered_endpoints.append(endpoint)
                                matched_models.append(model_name)
                                
                                if self.verbose:
                                    print(f"      ✓ 匹配成功: {model_name}")
                        
                        if matched_models:
                            print(f"   ✅ 端口 {port}: 找到 {len(matched_models)} 個匹配的模型")
                            for model_name in matched_models:
                                print(f"      ✓ {model_name}")
                        else:
                            print(f"   ⚠️ 端口 {port}: 沒有找到匹配的模型（目標: {self.base_model_name}）")
                            
                    except json.JSONDecodeError as e:
                        print(f"   ❌ 端口 {port}: JSON解析錯誤 - {str(e)}")
                        if self.verbose:
                            print(f"      原始回應: {response.text[:200]}...")
                            
                elif response.status_code == 404:
                    print(f"   ⚠️ 端口 {port}: API端點不存在 (404)")
                else:
                    print(f"   ❌ 端口 {port}: HTTP錯誤 {response.status_code}")
                    if self.verbose:
                        print(f"      回應: {response.text[:100]}...")
                        
            except requests.exceptions.ConnectTimeout:
                print(f"   ⏱️ 端口 {port}: 連接超時 ({self.timeout}s)")
            except requests.exceptions.ConnectionError:
                print(f"   🔌 端口 {port}: 連接失敗 (服務未啟動)")
            except requests.exceptions.ReadTimeout:
                print(f"   📡 端口 {port}: 讀取超時")
            except requests.exceptions.RequestException as e:
                print(f"   ❌ 端口 {port}: 請求錯誤 - {str(e)}")
            except Exception as e:
                print(f"   💥 端口 {port}: 未知錯誤 - {str(e)}")
                if self.verbose:
                    import traceback
                    print(f"      堆疊追蹤: {traceback.format_exc()}")
        
        return discovered_endpoints
    
    def _test_endpoints(self, endpoints: List[ModelEndpoint]) -> List[ModelEndpoint]:
        """測試端點可用性"""
        if not endpoints:
            print("   ℹ️ 沒有端點需要測試")
            return endpoints
            
        print(f"   🧪 開始測試 {len(endpoints)} 個端點...")
        
        for i, endpoint in enumerate(endpoints, 1):
            print(f"   [{i}/{len(endpoints)}] 測試 {endpoint.url} - {endpoint.model}")
            start_time = time.time()
            
            try:
                client = openai.OpenAI(
                    base_url=endpoint.url,
                    api_key="not-needed"
                )
                
                # 發送測試請求
                if self.verbose:
                    print(f"      📤 發送測試請求...")
                    
                response = client.chat.completions.create(
                    model=endpoint.model,
                    messages=[{"role": "user", "content": "測試"}],
                    max_tokens=10
                )
                
                endpoint.response_time = time.time() - start_time
                endpoint.active = True
                
                print(f"      ✅ 測試成功 (回應時間: {endpoint.response_time:.2f}s)")
                if self.verbose and response.choices:
                    print(f"      💬 測試回應: {response.choices[0].message.content}")
                
            except ImportError:
                endpoint.response_time = time.time() - start_time
                endpoint.active = False
                endpoint.error_count += 1
                print(f"      ❌ OpenAI庫未安裝，跳過功能測試")
                
            except Exception as e:
                endpoint.response_time = time.time() - start_time
                endpoint.active = False
                endpoint.error_count += 1
                
                # 分類錯誤類型
                error_type = type(e).__name__
                error_msg = str(e)
                
                if "Connection" in error_type:
                    print(f"      🔌 連接錯誤: {error_msg}")
                elif "Timeout" in error_type:
                    print(f"      ⏱️ 超時錯誤: {error_msg}")
                elif "API" in error_type or "model" in error_msg.lower():
                    print(f"      🤖 模型錯誤: {error_msg}")
                else:
                    print(f"      ❌ {error_type}: {error_msg}")
                
                if self.verbose:
                    import traceback
                    print(f"      📋 詳細錯誤: {traceback.format_exc().splitlines()[-1]}")
        
        # 統計結果
        active_count = sum(1 for ep in endpoints if ep.active)
        print(f"   📊 測試結果: {active_count}/{len(endpoints)} 個端點可用")
        
        return endpoints
    
    def _update_config_with_detected_models(self, endpoints: List[ModelEndpoint]) -> None:
        """更新配置文件中的模型端點資訊"""
        endpoint_configs = []
        for endpoint in endpoints:
            endpoint_configs.append({
                "url": endpoint.url,
                "model": endpoint.model,
                "active": endpoint.active
            })
        
        self.config_manager.config["models"]["endpoints"] = endpoint_configs
        self.config_manager.save_config()


class ModelPool:
    """模型池 - 管理多個AI模型客戶端實例"""
    
    def __init__(self, endpoints: List[ModelEndpoint]):
        self.endpoints = [ep for ep in endpoints if ep.active]
        self.clients = {}
        self.usage_stats = {}
        self.lock = threading.Lock()
        
        # 初始化客戶端
        for endpoint in self.endpoints:
            try:
                client = openai.OpenAI(
                    base_url=endpoint.url,
                    api_key="not-needed"
                )
                # 使用 URL + 模型名稱作為唯一鍵，支援同URL多模型
                client_key = f"{endpoint.url}#{endpoint.model}"
                self.clients[client_key] = {
                    'client': client,
                    'model': endpoint.model,
                    'endpoint': endpoint
                }
                self.usage_stats[client_key] = {
                    'requests': 0,
                    'errors': 0,
                    'total_time': 0.0
                }
                print(f"✅ 初始化客戶端: {endpoint.url} - {endpoint.model}")
            except Exception as e:
                print(f"❌ 初始化客戶端失敗 {endpoint.url} - {endpoint.model}: {e}")
    
    def get_client(self) -> Optional[Dict[str, Any]]:
        """取得可用的客戶端 (負載平衡)"""
        if not self.clients:
            return None
        
        with self.lock:
            # 選擇使用次數最少的客戶端
            min_requests = min(self.usage_stats[client_key]['requests'] for client_key in self.clients)
            for client_key, client_info in self.clients.items():
                if self.usage_stats[client_key]['requests'] == min_requests:
                    self.usage_stats[client_key]['requests'] += 1
                    return client_info
        
        # 降級到第一個可用客戶端
        return next(iter(self.clients.values()))
    
    def record_success(self, client_key: str, response_time: float) -> None:
        """記錄成功請求"""
        with self.lock:
            if client_key in self.usage_stats:
                self.usage_stats[client_key]['total_time'] += response_time
    
    def record_error(self, client_key: str) -> None:
        """記錄錯誤請求"""
        with self.lock:
            if client_key in self.usage_stats:
                self.usage_stats[client_key]['errors'] += 1
    
    def get_client_key(self, endpoint: ModelEndpoint) -> str:
        """取得客戶端鍵"""
        return f"{endpoint.url}#{endpoint.model}"
    
    def get_stats(self) -> Dict[str, Dict[str, Any]]:
        """取得使用統計"""
        with self.lock:
            return self.usage_stats.copy()
    
    def size(self) -> int:
        """取得池中客戶端數量"""
        return len(self.clients)


class ParallelGradingMixin:
    """並行批改混入類"""
    
    def __init_parallel__(self):
        """初始化並行處理組件"""
        self.config_manager = ConfigManager()
        self.parallel_config = self.config_manager.get_parallel_config()
        self.logging_config = self.config_manager.get_logging_config()
        self.progress_bar_config = self.config_manager.get_progress_bar_config()
        
        # 初始化模型池
        if self.parallel_config.get("enable_parallel", True):
            detector = ModelDetector(self.config_manager)
            endpoints = detector.detect_available_models()
            self.model_pool = ModelPool(endpoints)
            
            if self.model_pool.size() == 0:
                print("❌ 未找到可用模型，切換為單一模型模式")
                self.parallel_enabled = False
            else:
                self.parallel_enabled = True
                print(f"🚀 並行模式啟用：{self.model_pool.size()} 個模型實例")
        else:
            self.parallel_enabled = False
            self.model_pool = None
            print("📝 並行模式已停用，使用單一模型模式")
    
    def analyze_with_model_pool(self, student_code: str, answer_code: str, 
                              execution_result: str, system_prompt: str) -> str:
        """使用模型池進行AI分析"""
        if not self.parallel_enabled or not self.model_pool:
            # 降級到原始的單一模型方法
            return self._fallback_analyze(student_code, answer_code, execution_result, system_prompt)
        
        client_info = self.model_pool.get_client()
        if not client_info:
            return self._fallback_analyze(student_code, answer_code, execution_result, system_prompt)
        
        start_time = time.time()
        try:
            response = client_info['client'].chat.completions.create(
                model=client_info['model'],
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"""
請分析以下學生程式碼：

**學生程式碼：**
```python
{student_code}
```

**標準答案：**
```python
{answer_code}
```

**執行結果：**
{execution_result}

請提供詳細的批改建議，包括：
1. 程式碼品質評估
2. 邏輯錯誤分析
3. 改進建議
4. 學習重點
"""}
                ],
                max_tokens=1000,
                temperature=0.1
            )
            
            response_time = time.time() - start_time
            client_key = self.model_pool.get_client_key(client_info['endpoint'])
            self.model_pool.record_success(client_key, response_time)
            
            return response.choices[0].message.content
            
        except Exception as e:
            client_key = self.model_pool.get_client_key(client_info['endpoint'])
            self.model_pool.record_error(client_key)
            print(f"⚠️  模型請求失敗，使用備用方法: {e}")
            return self._fallback_analyze(student_code, answer_code, execution_result, system_prompt)
    
    def _fallback_analyze(self, student_code: str, answer_code: str, 
                         execution_result: str, system_prompt: str) -> str:
        """備用分析方法（需要在子類中實作）"""
        return "AI分析暫時不可用。"
    
    def grade_submissions_parallel(self, files: List[str], grade_func: Callable) -> List[Any]:
        """並行批改作業"""
        if not self.parallel_enabled or not self.model_pool:
            # 降級到順序處理
            return self._grade_submissions_sequential(files, grade_func)
        
        max_workers = min(
            self.parallel_config.get("max_workers", 4),
            self.model_pool.size(),
            len(files)
        )
        
        print(f"🔄 使用 {max_workers} 個並行處理器批改 {len(files)} 個檔案...")
        
        results = []
        total = len(files)
        
        # 準備進度條
        progress_bar_enabled = self.progress_bar_config.get("enabled", True) and TQDM_AVAILABLE
        show_detailed = self.progress_bar_config.get("show_detailed_progress", True)
        
        if progress_bar_enabled:
            # 使用 tqdm 進度條
            progress_bar_kwargs = {
                'total': total,
                'desc': '🔄 並行批改進度',
                'unit': 'files',
                'bar_format': self.progress_bar_config.get("bar_format", "{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}]"),
                'ascii': self.progress_bar_config.get("ascii", False),
                'position': self.progress_bar_config.get("position", 0),
                'leave': self.progress_bar_config.get("leave", True)
            }
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交任務
            future_to_file = {
                executor.submit(grade_func, file_path): file_path 
                for file_path in files
            }
            
            # 收集結果
            if progress_bar_enabled:
                with tqdm(**progress_bar_kwargs) as pbar:
                    for future in as_completed(future_to_file):
                        file_path = future_to_file[future]
                        try:
                            result = future.result(timeout=self.parallel_config.get("timeout_seconds", 60))
                            results.append(result)
                            
                            filename = os.path.basename(file_path)
                            pbar.set_description(f"🔄 完成: {filename}")
                            pbar.update(1)
                            
                            if show_detailed and self.logging_config.get("show_progress", True):
                                print(f"✓ {filename} - 分數：{result['總分']}")
                                
                        except Exception as e:
                            filename = os.path.basename(file_path)
                            pbar.set_description(f"❌ 錯誤: {filename}")
                            pbar.update(1)
                            if show_detailed:
                                print(f"❌ 處理失敗 {filename}: {e}")
            else:
                # 降級到原始進度顯示
                completed = 0
                for future in as_completed(future_to_file):
                    file_path = future_to_file[future]
                    try:
                        result = future.result(timeout=self.parallel_config.get("timeout_seconds", 60))
                        results.append(result)
                        completed += 1
                        
                        if self.logging_config.get("show_progress", True):
                            filename = os.path.basename(file_path)
                            progress = (completed / total) * 100
                            print(f"✓ [{completed}/{total}] ({progress:.1f}%) {filename} - 分數：{result['總分']}")
                            
                    except Exception as e:
                        completed += 1
                        print(f"❌ [{completed}/{total}] 處理失敗 {os.path.basename(file_path)}: {e}")
        
        # 顯示統計資訊
        if self.logging_config.get("show_model_stats", True):
            self._show_model_stats()
        
        return results
    
    def _grade_submissions_sequential(self, files: List[str], grade_func: Callable) -> List[Any]:
        """順序批改作業（備用方法）"""
        results = []
        
        # 準備進度條
        progress_bar_enabled = self.progress_bar_config.get("enabled", True) and TQDM_AVAILABLE
        show_detailed = self.progress_bar_config.get("show_detailed_progress", True)
        
        if progress_bar_enabled:
            # 使用 tqdm 進度條
            progress_bar_kwargs = {
                'total': len(files),
                'desc': '📝 順序批改進度',
                'unit': 'files',
                'bar_format': self.progress_bar_config.get("bar_format", "{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}]"),
                'ascii': self.progress_bar_config.get("ascii", False),
                'position': self.progress_bar_config.get("position", 0),
                'leave': self.progress_bar_config.get("leave", True)
            }
            
            with tqdm(**progress_bar_kwargs) as pbar:
                for file_path in files:
                    try:
                        result = grade_func(file_path)
                        results.append(result)
                        
                        filename = os.path.basename(file_path)
                        pbar.set_description(f"📝 完成: {filename}")
                        pbar.update(1)
                        
                        if show_detailed and self.logging_config.get("show_progress", True):
                            print(f"✓ {filename} - 分數：{result['總分']}")
                            
                    except Exception as e:
                        filename = os.path.basename(file_path)
                        pbar.set_description(f"❌ 錯誤: {filename}")
                        pbar.update(1)
                        if show_detailed:
                            print(f"❌ 處理失敗 {filename}: {e}")
        else:
            # 降級到原始進度顯示
            for i, file_path in enumerate(files, 1):
                try:
                    result = grade_func(file_path)
                    results.append(result)
                    
                    if self.logging_config.get("show_progress", True):
                        filename = os.path.basename(file_path)
                        progress = (i / len(files)) * 100
                        print(f"✓ [{i}/{len(files)}] ({progress:.1f}%) {filename} - 分數：{result['總分']}")
                        
                except Exception as e:
                    print(f"❌ [{i}/{len(files)}] 處理失敗 {os.path.basename(file_path)}: {e}")
        
        return results
    
    def _show_model_stats(self):
        """顯示模型使用統計"""
        if not self.model_pool:
            return
            
        stats = self.model_pool.get_stats()
        print("\n📊 模型使用統計：")
        print("-" * 50)
        
        for client_key, stat in stats.items():
            # 解析 client_key (格式: URL#模型名稱)
            if '#' in client_key:
                url, model = client_key.split('#', 1)
                display_name = f"{url} - {model}"
            else:
                display_name = client_key
                
            avg_time = stat['total_time'] / max(stat['requests'], 1)
            success_rate = (stat['requests'] - stat['errors']) / max(stat['requests'], 1) * 100
            
            print(f"🤖 {display_name}")
            print(f"   請求次數: {stat['requests']}")
            print(f"   錯誤次數: {stat['errors']}")
            print(f"   成功率: {success_rate:.1f}%")
            print(f"   平均回應時間: {avg_time:.2f}s")
            print()