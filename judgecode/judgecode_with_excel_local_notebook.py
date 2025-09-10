import os
import subprocess
import sys
import ast
import json
import re
import time
from datetime import datetime
import pandas as pd
import openai # 匯入 openai 函式庫
from parallel_grading import ParallelGradingMixin

class NotebookCodeJudge(ParallelGradingMixin):
    def __init__(self, answer_file="answers/ans01.py", submissions_dir="downloaded_files_from_drive"):
        self.answer_file = answer_file
        self.submissions_dir = submissions_dir
        self.base_score = 90  # 因為格式錯誤，滿分改為90分
        self.syntax_error_penalty = 5
        self.logic_error_penalty = 5
        self.results = []

        # 初始化並行處理系統
        self.__init_parallel__()
        
        # 設定本地 AI 模型客戶端（備用）
        # 如果並行模式失敗，會降級使用此客戶端
        try:
            self.client = openai.OpenAI(
                base_url="http://localhost:1234/v1",
                api_key="not-needed" # 本地模型不需要金鑰，但此欄位為必填
            )
            
            if not self.parallel_enabled:
                print("✅ 成功連接本地 AI 模型伺服器（單一模型模式）")
                
                # 測試模型是否載入
                if self.test_model_connection():
                    print("✅ 模型載入狀態確認正常")
                else:
                    print("⚠️  警告：模型可能未載入，請檢查 LM Studio 設定")
                
        except Exception as e:
            print(f"❌ 連接本地 AI 模型失敗：{e}")
            self.client = None

    def sanitize_for_excel(self, text):
        """清理文字中的ANSI逃逸序列和其他Excel不相容字元"""
        if not text:
            return text
            
        # 移除ANSI逃逸序列 (顏色碼、格式碼等)
        ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
        text = ansi_escape.sub('', text)
        
        # 移除常見的ANSI顏色碼格式 [數字m
        text = re.sub(r'\[\d+(;\d+)*m', '', text)
        
        # 移除單獨的ANSI碼 [數字
        text = re.sub(r'\[\d+', '', text)
        
        # 移除其他可能的控制字元
        text = re.sub(r'[\x00-\x08\x0B-\x0C\x0E-\x1F\x7F-\x9F]', '', text)
        
        # 確保文字不會太長 (Excel欄位限制)
        if len(text) > 32000:
            text = text[:32000] + "... (截斷)"
            
        return text.strip()

    def test_model_connection(self):
        """測試本地 AI 模型是否正常載入"""
        if not self.client:
            return False
        
        try:
            # 發送一個簡單的測試請求
            response = self.client.chat.completions.create(
                model="deepseek-r1-0528-qwen3-8b-mlx",
                messages=[
                    {"role": "user", "content": "測試"}
                ],
                max_tokens=10,
                temperature=0.1
            )
            return True
        except Exception as e:
            # 檢查是否是模型未載入的錯誤
            error_msg = str(e).lower()
            if "model_not_found" in error_msg or "no models loaded" in error_msg:
                print("❌ 模型未載入錯誤：請在 LM Studio 中載入模型")
                print("   解決方法：")
                print("   1. 打開 LM Studio")
                print("   2. 在 '我的模型' 頁面載入一個模型")
                print("   3. 確認服務器在 localhost:1234 運行")
            return False

    def load_notebook(self, file_path):
        """讀取 Jupyter Notebook 檔案"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                notebook_data = json.load(f)
            return True, notebook_data
        except json.JSONDecodeError as e:
            return False, f"JSON格式錯誤：{str(e)}"
        except Exception as e:
            return False, f"檔案讀取錯誤：{str(e)}"

    def extract_code_from_notebook(self, notebook_data):
        """從 Notebook 資料中提取所有程式碼 cells"""
        code_cells = []
        try:
            cells = notebook_data.get('cells', [])
            for cell in cells:
                if cell.get('cell_type') == 'code':
                    source = cell.get('source', [])
                    if isinstance(source, list):
                        code_content = ''.join(source)
                    else:
                        code_content = source
                    if code_content.strip():  # 只保留非空的程式碼
                        code_cells.append(code_content)
            
            # 將所有程式碼合併為一個字串
            combined_code = '\n\n'.join(code_cells)
            return combined_code
        except Exception as e:
            return f"# 程式碼提取失敗：{str(e)}"

    def check_syntax(self, code_content):
        """檢查程式碼語法是否正確"""
        try:
            ast.parse(code_content)
            return True, None
        except SyntaxError as e:
            return False, str(e)

    def analyze_with_local_model(self, student_code, answer_code, analysis_info):
        """使用本地 AI 模型分析程式碼並提供建議"""
        system_prompt = "你是一位專業的 Python 程式碼助教，擅長分析 Jupyter Notebook 程式碼。請用繁體中文提供專業但友善的批改建議，並能判斷邏輯錯誤。"
        
        # 嘗試使用模型池進行分析
        if self.parallel_enabled:
            return self.analyze_with_model_pool(
                student_code, answer_code, analysis_info, system_prompt
            )
        
        # 降級到單一模型方法
        return self._fallback_analyze(student_code, answer_code, analysis_info, system_prompt)
    
    def _fallback_analyze(self, student_code, answer_code, analysis_info, system_prompt):
        """備用單一模型分析方法"""
        if not self.client:
            return "本地 AI 模型未成功連接，無法進行分析。"

        prompt_content = f"""
        請分析以下學生的 Jupyter Notebook 程式碼作業，並提供中文的詳細批改建議。
        
        正確答案程式碼：
        ```python
        {answer_code}
        ```
        
        學生提交的程式碼（從 Notebook 提取）：
        ```python
        {student_code}
        ```
        
        分析資訊：{analysis_info}
        
        請提供：
        1. 程式碼邏輯正確性分析（與標準答案比較）
        2. 程式碼結構和風格建議
        3. 可能的邏輯錯誤識別
        4. 學習建議和改進方向
        5. 建議扣分項目（如果有邏輯錯誤，請說明應扣多少分，最多扣50分）
        
        注意：由於無法執行 Notebook，請重點關注邏輯分析。
        請用繁體中文回答，並保持專業但友善的語氣。
        """
        
        try:
            response = self.client.chat.completions.create(
                model="deepseek-r1-0528-qwen3-8b-mlx", # 使用實際可用的模型名稱
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt_content}
                ],
                temperature=0.7,
            )

            raw_content = response.choices[0].message.content

            # 移除模型輸出中可能包含的 <think> 標籤
            if '</think>' in raw_content:
                actual_content = raw_content.split('</think>', 1)[1].strip()
                return actual_content
            else:
                return raw_content.strip()

        except Exception as e:
            error_msg = str(e).lower()
            
            if "model_not_found" in error_msg or "no models loaded" in error_msg:
                return """❌ AI 分析失敗：模型未載入

**問題**：LM Studio 伺服器運行中，但沒有載入任何模型。

**解決方法**：
1. 打開 LM Studio 應用程式
2. 前往 "我的模型" 或 "My Models" 頁面
3. 選擇並載入一個語言模型（建議載入中文友好的模型）
4. 確認模型載入完成後重新執行批改程式

**或使用命令行**：
```bash
lms load <model_name>
```

如果問題持續，請檢查：
- LM Studio 是否在 localhost:1234 運行
- 防火牆是否阻擋連接
- 模型檔案是否正確下載"""
            elif "connection" in error_msg or "timeout" in error_msg:
                return """❌ AI 分析失敗：連接問題

**問題**：無法連接到 LM Studio 伺服器。

**解決方法**：
1. 確認 LM Studio 伺服器正在運行
2. 檢查伺服器地址是否為 localhost:1234
3. 重啟 LM Studio 應用程式
4. 檢查防火牆設定"""
            else:
                return f"""❌ AI 分析失敗：未知錯誤

**錯誤詳情**：{str(e)}

**建議**：
1. 檢查 LM Studio 狀態
2. 確認模型已正確載入
3. 重啟 LM Studio 後再試

如問題持續，請查看完整錯誤訊息或聯繫技術支援。"""

    def extract_ai_penalty(self, ai_analysis):
        """從 AI 分析中提取建議的扣分"""
        # 簡單的模式匹配來提取扣分建議
        penalty = 0
        try:
            import re
            # 尋找類似 "扣5分"、"扣 10 分"、"建議扣分：15分" 的模式
            patterns = [
                r'扣\s*(\d+)\s*分',
                r'建議扣分[：:]\s*(\d+)\s*分',
                r'應扣\s*(\d+)\s*分',
                r'減\s*(\d+)\s*分'
            ]
            
            for pattern in patterns:
                matches = re.findall(pattern, ai_analysis)
                if matches:
                    penalty += sum(int(match) for match in matches)
            
            # 限制最大扣分為50分
            return min(penalty, 50)
        except:
            return 0

    def grade_submission(self, submission_file):
        """批改單一作業檔案"""
        print(f"正在批改：{submission_file}")
        
        result = {
            "檔案名稱": submission_file,
            "批改時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "總分": self.base_score,
            "扣分項目": [],
            "錯誤訊息": [],
            "執行結果": "Notebook 格式，不執行程式碼",
            "AI助教分析": ""
        }

        # 讀取 Notebook 檔案
        notebook_ok, notebook_data = self.load_notebook(submission_file)
        if not notebook_ok:
            result["扣分項目"].append(f"檔案格式錯誤 (-{self.base_score}分)")
            result["錯誤訊息"].append(f"Notebook 讀取失敗：{notebook_data}")
            result["總分"] = 0
            result["AI助教分析"] = f"檔案格式錯誤，無法進行分析：{notebook_data}"
            return result

        # 提取程式碼
        student_code = self.extract_code_from_notebook(notebook_data)
        
        # 讀取標準答案
        try:
            with open(self.answer_file, 'r', encoding='utf-8') as f:
                answer_code = f.read()
        except Exception as e:
            result["錯誤訊息"].append(f"無法讀取標準答案：{str(e)}")
            answer_code = "# 標準答案讀取失敗"

        # 檢查語法
        syntax_ok, syntax_error = self.check_syntax(student_code)
        if not syntax_ok:
            result["扣分項目"].append(f"語法錯誤 (-{self.syntax_error_penalty}分)")
            result["錯誤訊息"].append(f"語法錯誤：{syntax_error}")
            result["總分"] -= self.syntax_error_penalty
            
            analysis_info = f"語法錯誤：{syntax_error}"
        else:
            analysis_info = "語法檢查通過，請分析邏輯正確性"

        # AI 分析
        result["AI助教分析"] = self.analyze_with_local_model(
            student_code, answer_code, analysis_info
        )

        # 從 AI 分析中提取建議扣分
        ai_penalty = self.extract_ai_penalty(result["AI助教分析"])
        if ai_penalty > 0:
            result["扣分項目"].append(f"AI 分析發現邏輯錯誤 (-{ai_penalty}分)")
            result["總分"] -= ai_penalty

        result["總分"] = max(0, result["總分"])
        
        return result

    def generate_markdown_report(self, result, output_file):
        """生成 Markdown 格式的批改報告"""
        max_score = self.base_score
        markdown_content = f"""# Jupyter Notebook 作業批改報告

## 基本資訊
- **檔案名稱**: {result['檔案名稱']}
- **批改時間**: {result['批改時間']}
- **總分**: {result['總分']}/{max_score}

## 評分細節

### 扣分項目
"""
        
        if result["扣分項目"]:
            for item in result["扣分項目"]:
                markdown_content += f"- {item}\n"
        else:
            markdown_content += "- 無扣分項目（滿分！）\n"
            
        markdown_content += f"""
### 錯誤訊息
"""
        
        if result["錯誤訊息"]:
            for error in result["錯誤訊息"]:
                markdown_content += f"- {error}\n"
        else:
            markdown_content += "- 無錯誤\n"
            
        markdown_content += f"""
### 處理結果
{result['執行結果']}

## AI 助教分析與建議
{result['AI助教分析']}

---

> 此報告由 Jupyter Notebook 自動批改系統生成，使用本地大型語言模型進行程式碼分析
> 注意：由於格式錯誤（應提交 .py 檔案），此次作業滿分為 {max_score} 分
"""
        
        # 將最終組合好的完整內容寫入檔案
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(markdown_content)
    
    def parse_result_for_excel(self, result):
        """將批改結果轉換為Excel格式的資料"""
        # 只取檔案名稱，去掉路徑和副檔名
        filename = os.path.basename(result['檔案名稱']).replace('.ipynb', '')
        
        # 合併扣分項目
        deductions = '; '.join(result['扣分項目']) if result['扣分項目'] else '無扣分'
        
        # 取主要錯誤訊息（只取前3行重要的）
        main_errors = []
        for error in result['錯誤訊息'][:3]:
            if error and not error.startswith('無錯誤'):
                main_errors.append(error)
        main_error_text = '; '.join(main_errors) if main_errors else '無錯誤'
        
        # 判斷執行狀態
        if '檔案格式錯誤' in str(result['錯誤訊息']):
            status = 'Notebook 格式錯誤'
        elif '語法錯誤' in str(result['錯誤訊息']):
            status = 'Notebook 語法錯誤'
        elif result['總分'] == self.base_score:
            status = 'Notebook 完全正確'
        elif result['總分'] > 0:
            status = 'Notebook 部分正確'
        else:
            status = 'Notebook 嚴重錯誤'
        
        # 清理所有文字欄位以確保Excel相容性
        return {
            '學生檔案': self.sanitize_for_excel(filename),
            '總分': result['總分'],
            '執行狀態': self.sanitize_for_excel(status),
            '批改時間': result['批改時間'],
            '扣分項目': self.sanitize_for_excel(deductions),
            '主要錯誤': self.sanitize_for_excel(main_error_text)
        }
            
    def export_to_excel(self, output_file="grading_summary_notebook.xlsx"):
        """將所有批改結果匯出至Excel檔案"""
        if not self.results:
            print("沒有批改結果可以匯出")
            return False
        
        # 轉換結果為Excel格式
        excel_data = []
        for result in self.results:
            excel_row = self.parse_result_for_excel(result)
            excel_data.append(excel_row)
        
        # 建立DataFrame
        df = pd.DataFrame(excel_data)
        
        # 重新排序欄位
        column_order = ['學生檔案', '總分', '執行狀態', '批改時間', '扣分項目', '主要錯誤']
        df = df[column_order]
        
        # 按分數排序（高分在前）
        df = df.sort_values('總分', ascending=False)
        
        # 重設索引
        df.reset_index(drop=True, inplace=True)
        
        try:
            # 匯出至Excel
            with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
                df.to_excel(writer, sheet_name='Notebook批改結果總覽', index=False)
                
                # 取得工作表以進行格式設定
                worksheet = writer.sheets['Notebook批改結果總覽']
                
                # 自動調整欄寬
                for column in worksheet.columns:
                    max_length = 0
                    column_cells = [cell for cell in column]
                    
                    for cell in column_cells:
                        try:
                            if len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    
                    adjusted_width = min(max_length + 2, 50) # 最大寬度50
                    worksheet.column_dimensions[column_cells[0].column_letter].width = adjusted_width
            
            print(f"\n✅ Excel匯出成功！")
            print(f"📊 總共處理了 {len(excel_data)} 份 Notebook 作業")
            print(f"📁 Excel檔案已儲存為：{output_file}")
            
            # 顯示統計資訊
            print(f"\n📈 成績統計：")
            print(f"   平均分數：{df['總分'].mean():.1f}")
            print(f"   最高分數：{df['總分'].max()}")
            print(f"   最低分數：{df['總分'].min()}")
            print(f"   滿分人數：{len(df[df['總分'] == self.base_score])}")
            
            return True
            
        except Exception as e:
            print(f"匯出Excel失敗：{e}")
            return False
            
    def _grade_single_notebook(self, submission_path):
        """批改單一Notebook檔案（用於並行處理）"""
        reports_dir = "grading_reports"
        
        # 批改作業
        result = self.grade_submission(submission_path)
        
        # 生成報告檔名
        notebook_file = os.path.basename(submission_path)
        report_filename = notebook_file.replace('.ipynb', '_notebook_report.md')
        report_path = os.path.join(reports_dir, report_filename)
        
        # 生成 Markdown 報告
        self.generate_markdown_report(result, report_path)
        
        return result
    
    def grade_all_submissions(self, export_excel=True):
        """批改所有作業並可選擇匯出Excel"""
        if not os.path.exists(self.submissions_dir):
            print(f"找不到作業資料夾：{self.submissions_dir}")
            return
            
        reports_dir = "grading_reports"
        os.makedirs(reports_dir, exist_ok=True)
        
        notebook_files = [f for f in os.listdir(self.submissions_dir) if f.endswith('.ipynb')]
        
        if not notebook_files:
            print("沒有找到任何 Jupyter Notebook 作業檔案")
            return
            
        print(f"找到 {len(notebook_files)} 個 Notebook 作業檔案")
        print("=" * 50)
        
        # 準備文件路徑列表
        file_paths = [os.path.join(self.submissions_dir, notebook_file) for notebook_file in notebook_files]
        
        # 使用並行處理或順序處理
        if self.parallel_enabled:
            print(f"🚀 啟用並行模式，使用 {self.model_pool.size()} 個AI模型實例")
            self.results = self.grade_submissions_parallel(file_paths, self._grade_single_notebook)
        else:
            print("📝 使用順序處理模式")
            self.results = self._grade_submissions_sequential(file_paths, self._grade_single_notebook)
            
        print(f"\n批改完成！所有報告已儲存在 {reports_dir} 資料夾中")
        
        # 如果需要匯出Excel
        if export_excel:
            print("\n正在匯出Excel總表...")
            self.export_to_excel()

if __name__ == "__main__":
    # 記錄開始時間
    start_time = time.time()
    
    # 建立批改系統實例
    judge = NotebookCodeJudge()
    
    # 批改所有 Notebook 作業並匯出Excel
    judge.grade_all_submissions(export_excel=True)
    
    # 計算並顯示總執行時間
    end_time = time.time()
    total_time = end_time - start_time
    
    if total_time >= 60:
        minutes = int(total_time // 60)
        seconds = total_time % 60
        print(f"\n⏱️  總執行時間: {minutes} 分 {seconds:.1f} 秒")
    else:
        print(f"\n⏱️  總執行時間: {total_time:.1f} 秒")