#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LMStudio 模型診斷工具
用於診斷並解決模型偵測問題
"""

import os
import json
import time
import requests
import socket
from typing import Dict, List, Any

# 嘗試導入 ConfigManager，如果失敗則使用簡化版本
try:
    from parallel_grading import ConfigManager
except ImportError:
    # 簡化的配置管理器
    class ConfigManager:
        def __init__(self, config_path: str = "config.json"):
            self.config_path = config_path
            self.config = self.load_config()
        
        def load_config(self):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except FileNotFoundError:
                return {
                    "models": {
                        "auto_detect": True,
                        "base_model_name": "deepseek-r1-0528-qwen3-8b-mlx",
                        "scan_ports": [1234, 1235, 1236, 1237, 1238, 1239, 1240],
                        "detection_timeout": 10
                    }
                }
        
        def get_model_config(self):
            return self.config.get("models", {})

class ModelDiagnostic:
    """模型診斷工具"""
    
    def __init__(self):
        self.config_manager = ConfigManager()
        self.model_config = self.config_manager.get_model_config()
        self.base_model_name = self.model_config.get("base_model_name", "deepseek-r1-0528-qwen3-8b-mlx")
        self.scan_ports = self.model_config.get("scan_ports", [1234])
        self.timeout = self.model_config.get("detection_timeout", 10)
        
    def check_port_availability(self, port: int) -> bool:
        """檢查端口是否有服務運行"""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(2)
                result = sock.connect_ex(('localhost', port))
                return result == 0
        except Exception:
            return False
    
    def get_models_from_port(self, port: int) -> Dict[str, Any]:
        """從指定端口獲取模型清單"""
        url = f"http://localhost:{port}/v1"
        models_url = f"{url}/models"
        
        result = {
            'port': port,
            'url': url,
            'accessible': False,
            'models': [],
            'error': None,
            'response_time': 0,
            'http_status': None
        }
        
        start_time = time.time()
        try:
            response = requests.get(models_url, timeout=self.timeout)
            result['response_time'] = time.time() - start_time
            result['http_status'] = response.status_code
            
            if response.status_code == 200:
                try:
                    models_data = response.json()
                    result['models'] = models_data.get("data", [])
                    result['accessible'] = True
                    result['raw_response'] = models_data
                except json.JSONDecodeError as e:
                    result['error'] = f"JSON解析錯誤: {str(e)}"
                    result['raw_text'] = response.text[:500]
            else:
                result['error'] = f"HTTP錯誤 {response.status_code}"
                result['raw_text'] = response.text[:200]
                
        except requests.exceptions.ConnectTimeout:
            result['error'] = f"連接超時 ({self.timeout}s)"
            result['response_time'] = time.time() - start_time
        except requests.exceptions.ConnectionError:
            result['error'] = "連接失敗 (服務未啟動)"
            result['response_time'] = time.time() - start_time
        except requests.exceptions.ReadTimeout:
            result['error'] = "讀取超時"
            result['response_time'] = time.time() - start_time
        except Exception as e:
            result['error'] = f"未知錯誤: {str(e)}"
            result['response_time'] = time.time() - start_time
            
        return result
    
    def _is_model_match(self, model_name: str, target_name: str) -> bool:
        """智慧模型名稱匹配邏輯 (與 parallel_grading.py 保持一致)"""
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

    def analyze_model_matching(self, models: List[Dict], target_model: str) -> Dict[str, Any]:
        """分析模型名稱匹配情況"""
        matching_models = []
        partial_matches = []
        all_models = []
        
        for model in models:
            model_name = model.get("id", "")
            all_models.append(model_name)
            
            # 使用智慧匹配邏輯
            if self._is_model_match(model_name, target_model):
                matching_models.append(model_name)
            # 簡單的部分匹配作為備選
            elif any(part in model_name.lower() for part in target_model.lower().split('-') if len(part) > 2):
                partial_matches.append(model_name)
        
        return {
            'all_models': all_models,
            'exact_matches': matching_models,
            'partial_matches': partial_matches,
            'total_models': len(models),
            'matching_count': len(matching_models)
        }
    
    def run_comprehensive_diagnosis(self):
        """執行全面診斷"""
        print("🔍 LMStudio 模型診斷工具")
        print("=" * 60)
        print(f"🎯 目標模型: {self.base_model_name}")
        print(f"🔧 掃描端口: {self.scan_ports}")
        print(f"⏱️ 超時設定: {self.timeout} 秒")
        print()
        
        # 第一步：檢查端口可用性
        print("📡 第一步：檢查端口服務狀態")
        print("-" * 40)
        port_status = {}
        for port in self.scan_ports:
            is_open = self.check_port_availability(port)
            port_status[port] = is_open
            status = "✅ 開啟" if is_open else "❌ 關閉"
            print(f"   端口 {port}: {status}")
        
        print()
        
        # 第二步：檢查API回應
        print("🔌 第二步：檢查API端點回應")
        print("-" * 40)
        api_results = []
        for port in self.scan_ports:
            print(f"📊 檢查端口 {port}...")
            result = self.get_models_from_port(port)
            api_results.append(result)
            
            if result['accessible']:
                print(f"   ✅ 成功連接 (回應時間: {result['response_time']:.2f}s)")
                print(f"   📋 找到 {len(result['models'])} 個模型")
            else:
                print(f"   ❌ 連接失敗: {result['error']}")
                print(f"   ⏱️ 回應時間: {result['response_time']:.2f}s")
            
            print()
        
        # 第三步：分析模型匹配
        print("🤖 第三步：分析模型名稱匹配")
        print("-" * 40)
        total_matching = 0
        for result in api_results:
            if result['accessible']:
                port = result['port']
                analysis = self.analyze_model_matching(result['models'], self.base_model_name)
                total_matching += analysis['matching_count']
                
                print(f"📊 端口 {port} 分析結果:")
                print(f"   總模型數: {analysis['total_models']}")
                print(f"   匹配模型數: {analysis['matching_count']}")
                
                if analysis['exact_matches']:
                    print(f"   ✅ 匹配的模型:")
                    for model in analysis['exact_matches']:
                        print(f"      - {model}")
                else:
                    print(f"   ⚠️ 沒有找到匹配的模型")
                
                if analysis['all_models']:
                    print(f"   📋 所有可用模型:")
                    for model in analysis['all_models']:
                        print(f"      - {model}")
                else:
                    print(f"   ❌ 沒有模型可用")
                
                print()
        
        # 第四步：診斷結果總結
        print("📈 第四步：診斷結果總結")
        print("-" * 40)
        open_ports = sum(1 for status in port_status.values() if status)
        accessible_apis = sum(1 for result in api_results if result['accessible'])
        
        print(f"🔌 開啟的端口: {open_ports}/{len(self.scan_ports)}")
        print(f"📡 可訪問的API: {accessible_apis}/{len(self.scan_ports)}")
        print(f"🤖 匹配的模型總數: {total_matching}")
        
        # 問題診斷和建議
        print()
        print("💡 問題診斷和建議:")
        print("-" * 40)
        
        if open_ports == 0:
            print("❌ 沒有任何端口開啟")
            print("   建議：啟動 LMStudio 並確保API服務器正在運行")
        elif open_ports < len(self.scan_ports):
            closed_ports = [port for port, status in port_status.items() if not status]
            print(f"⚠️ 以下端口未開啟: {closed_ports}")
            print("   建議：檢查這些端口上的LMStudio實例是否正確啟動")
        
        if accessible_apis == 0:
            print("❌ 沒有任何API端點可訪問")
            print("   建議：檢查LMStudio的API設定，確保啟用了OpenAI Compatible API")
        elif accessible_apis < open_ports:
            print("⚠️ 某些端口有服務但API無法訪問")
            print("   建議：檢查API路徑和格式設定")
        
        if total_matching == 0:
            print("❌ 沒有找到匹配的模型")
            print(f"   建議：檢查模型名稱是否包含 '{self.base_model_name}'")
            print("   或者修改 config.json 中的 base_model_name 設定")
        elif total_matching < len(self.scan_ports):
            print("⚠️ 匹配的模型數量少於預期")
            print("   建議：確保所有LMStudio實例都載入了正確的模型")
        
        print()
        print("🔧 偵錯模式：如需詳細資訊，請在 config.json 中設定 'verbose': true")
        
        return {
            'port_status': port_status,
            'api_results': api_results,
            'total_matching': total_matching,
            'open_ports': open_ports,
            'accessible_apis': accessible_apis
        }
    
    def test_specific_port(self, port: int):
        """測試指定端口的詳細資訊"""
        print(f"🔍 詳細檢查端口 {port}")
        print("=" * 40)
        
        # 檢查端口可用性
        is_open = self.check_port_availability(port)
        print(f"🔌 端口狀態: {'✅ 開啟' if is_open else '❌ 關閉'}")
        
        if not is_open:
            print("❌ 端口未開啟，無法繼續檢查")
            return
        
        # 獲取API資訊
        result = self.get_models_from_port(port)
        
        print(f"📡 API狀態: {'✅ 可訪問' if result['accessible'] else '❌ 無法訪問'}")
        print(f"⏱️ 回應時間: {result['response_time']:.2f}s")
        
        if result['http_status']:
            print(f"🌐 HTTP狀態: {result['http_status']}")
        
        if result['error']:
            print(f"❌ 錯誤: {result['error']}")
            if 'raw_text' in result:
                print(f"📄 原始回應: {result['raw_text']}")
        
        if result['accessible'] and result['models']:
            print(f"🤖 找到 {len(result['models'])} 個模型:")
            analysis = self.analyze_model_matching(result['models'], self.base_model_name)
            
            for model in result['models']:
                model_name = model.get('id', 'Unknown')
                is_match = self._is_model_match(model_name, self.base_model_name)
                status = "✅" if is_match else "➖"
                print(f"   {status} {model_name}")
            
            print(f"\n🎯 匹配分析:")
            print(f"   匹配數量: {analysis['matching_count']}")
            print(f"   總模型數: {analysis['total_models']}")

def main():
    """主函數"""
    import sys
    
    diagnostic = ModelDiagnostic()
    
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
            diagnostic.test_specific_port(port)
        except ValueError:
            print("❌ 請提供有效的端口號")
            print("用法: python diagnose_models.py [端口號]")
    else:
        diagnostic.run_comprehensive_diagnosis()

if __name__ == "__main__":
    main()