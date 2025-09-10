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

class PythonCodeJudge(ParallelGradingMixin):
    def __init__(self, answer_file="answers/ans01.py", submissions_dir="downloaded_files_from_drive"):
        self.answer_file = answer_file
        self.submissions_dir = submissions_dir
        self.base_score = 100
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

    def check_syntax(self, file_path):
        """檢查程式碼語法是否正確"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                code = f.read()
            ast.parse(code)
            return True, None
        except SyntaxError as e:
            return False, str(e)

    def execute_code(self, file_path):
        """執行程式碼並捕獲輸出"""
        try:
            abs_file_path = os.path.abspath(file_path)
            process = subprocess.Popen(
                [sys.executable, abs_file_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=None,
                env=dict(os.environ, PYTHONIOENCODING='utf-8')
            )
            
            try:
                stdout_bytes, stderr_bytes = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                return False, "程式執行超時（超過10秒）", None
            
            def safe_decode(data):
                if isinstance(data, str):
                    return data
                if isinstance(data, bytes):
                    for encoding in ['utf-8', 'cp950', 'big5', 'gbk', 'utf-16']:
                        try:
                            return data.decode(encoding)
                        except:
                            continue
                    return data.decode('utf-8', errors='replace')
                return str(data)
            
            stdout = safe_decode(stdout_bytes)
            stderr = safe_decode(stderr_bytes)
            
            if process.returncode != 0:
                return False, stderr, None
            return True, None, stdout
            
        except Exception as e:
            return False, str(e), None

    def compare_outputs(self, student_output, answer_output):
        """比較學生輸出和標準答案輸出"""
        student_lines = student_output.strip().split('\n')
        answer_lines = answer_output.strip().split('\n')
        
        student_lines = [line.strip() for line in student_lines]
        answer_lines = [line.strip() for line in answer_lines]
        
        if student_lines == answer_lines:
            return True, []
        
        differences = []
        max_lines = max(len(student_lines), len(answer_lines))
        
        for i in range(max_lines):
            student_line = student_lines[i] if i < len(student_lines) else ""
            answer_line = answer_lines[i] if i < len(answer_lines) else ""
            
            if student_line != answer_line:
                differences.append(f"第{i+1}行: 期望'{answer_line}' 實際'{student_line}'")
        
        return False, differences

    def analyze_with_local_model(self, student_code, answer_code, execution_result):
        """使用本地 AI 模型分析程式碼並提供建議"""
        system_prompt = "你是一位專業的 Python 程式碼助教，請用繁體中文提供專業但友善的批改建議。"
        
        # 嘗試使用模型池進行分析
        if self.parallel_enabled:
            return self.analyze_with_model_pool(
                student_code, answer_code, execution_result, system_prompt
            )
        
        # 降級到單一模型方法
        return self._fallback_analyze(student_code, answer_code, execution_result, system_prompt)
    
    def _fallback_analyze(self, student_code, answer_code, execution_result, system_prompt):
        """備用單一模型分析方法"""
        if not self.client:
            return "本地 AI 模型未成功連接，無法進行分析。"

        prompt_content = f"""
        請分析以下學生的 Python 程式碼作業，並提供中文的詳細批改建議。
        
        正確答案程式碼：
        ```python
        {answer_code}
        ```
        
        學生提交的程式碼：
        ```python
        {student_code}
        ```
        
        執行結果：{execution_result}
        
        請提供：
        1. 程式碼差異分析
        2. 邏輯錯誤（如果有的話）
        3. 程式碼風格建議
        4. 學習建議和改進方向
        
        請用中文回答，並保持專業但友善的語氣。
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
            return f"本地模型 API 分析失敗：{str(e)}"

    def grade_submission(self, submission_file):
        """批改單一作業檔案"""
        print(f"正在批改：{submission_file}")
        
        result = {
            "檔案名稱": submission_file,
            "批改時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "總分": self.base_score,
            "扣分項目": [],
            "錯誤訊息": [],
            "執行結果": "",
            "AI助教分析": "" # 將 "Gemini分析" 改為通用名稱
        }
        
        with open(submission_file, 'r', encoding='utf-8') as f:
            student_code = f.read()
            
        with open(self.answer_file, 'r', encoding='utf-8') as f:
            answer_code = f.read()
            
        syntax_ok, syntax_error = self.check_syntax(submission_file)
        if not syntax_ok:
            result["扣分項目"].append(f"語法錯誤 (-{self.syntax_error_penalty}分)")
            result["錯誤訊息"].append(f"語法錯誤：{syntax_error}")
            result["總分"] -= self.syntax_error_penalty
            result["執行結果"] = "語法錯誤，無法執行"
            
            result["AI助教分析"] = self.analyze_with_local_model(
                student_code, answer_code, f"語法錯誤：{syntax_error}"
            )
            return result
            
        student_success, student_error, student_output = self.execute_code(submission_file)
        answer_success, answer_error, answer_output = self.execute_code(self.answer_file)
        
        if not student_success:
            result["扣分項目"].append(f"執行錯誤 (-{self.logic_error_penalty}分)")
            result["錯誤訊息"].append(f"執行錯誤：{student_error}")
            result["總分"] -= self.logic_error_penalty
            result["執行結果"] = f"執行失敗：{student_error}"
        else:
            result["執行結果"] = f"執行成功\n輸出內容：\n{student_output}"
            
            if answer_success:
                outputs_match, differences = self.compare_outputs(student_output, answer_output)
                if not outputs_match:
                    logic_errors = len(differences)
                    logic_errors = max(1, min(logic_errors, 10))
                    penalty = logic_errors * self.logic_error_penalty
                    result["扣分項目"].append(f"輸出結果不正確 ({logic_errors}處邏輯錯誤，-{penalty}分)")
                    result["總分"] -= penalty
                    result["錯誤訊息"].extend([f"輸出與標準答案不符："] + differences[:5])
                    
        execution_info = result["執行結果"] + "\n" + "\n".join(result["錯誤訊息"])
        result["AI助教分析"] = self.analyze_with_local_model(student_code, answer_code, execution_info)
        
        result["總分"] = max(0, result["總分"])
        
        return result

    def generate_markdown_report(self, result, output_file):
        """生成 Markdown 格式的批改報告"""
        markdown_content = f"""# 程式作業批改報告

## 基本資訊
- **檔案名稱**: {result['檔案名稱']}
- **批改時間**: {result['批改時間']}
- **總分**: {result['總分']}/100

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
### 執行結果
{result['執行結果']}

## AI 助教分析與建議
{result['AI助教分析']}

---

> 此報告由自動批改系統生成，使用本地大型語言模型進行程式碼分析
"""
        
        # 將最終組合好的完整內容寫入檔案
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(markdown_content)
    
    def parse_result_for_excel(self, result):
        """將批改結果轉換為Excel格式的資料"""
        # 只取檔案名稱，去掉路徑和副檔名
        filename = os.path.basename(result['檔案名稱']).replace('.py', '')
        
        # 合併扣分項目
        deductions = '; '.join(result['扣分項目']) if result['扣分項目'] else '無扣分'
        
        # 取主要錯誤訊息（只取前3行重要的）
        main_errors = []
        for error in result['錯誤訊息'][:3]:
            if error and not error.startswith('無錯誤'):
                main_errors.append(error)
        main_error_text = '; '.join(main_errors) if main_errors else '無錯誤'
        
        # 判斷執行狀態
        if '語法錯誤' in str(result['錯誤訊息']):
            status = '語法錯誤'
        elif '執行錯誤' in str(result['錯誤訊息']):
            status = '執行失敗'
        elif '執行成功' in result['執行結果']:
            if result['總分'] == 100:
                status = '完全正確'
            else:
                status = '執行成功(有邏輯錯誤)'
        else:
            status = '未知'
        
        # 清理所有文字欄位以確保Excel相容性
        return {
            '學生檔案': self.sanitize_for_excel(filename),
            '總分': result['總分'],
            '執行狀態': self.sanitize_for_excel(status),
            '批改時間': result['批改時間'],
            '扣分項目': self.sanitize_for_excel(deductions),
            '主要錯誤': self.sanitize_for_excel(main_error_text)
        }
            
    def export_to_excel(self, output_file="grading_summary.xlsx"):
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
                df.to_excel(writer, sheet_name='批改結果總覽', index=False)
                
                # 取得工作表以進行格式設定
                worksheet = writer.sheets['批改結果總覽']
                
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
            print(f"📊 總共處理了 {len(excel_data)} 份作業")
            print(f"📁 Excel檔案已儲存為：{output_file}")
            
            # 顯示統計資訊
            print(f"\n📈 成績統計：")
            print(f"   平均分數：{df['總分'].mean():.1f}")
            print(f"   最高分數：{df['總分'].max()}")
            print(f"   最低分數：{df['總分'].min()}")
            print(f"   滿分人數：{len(df[df['總分'] == 100])}")
            
            return True
            
        except Exception as e:
            print(f"匯出Excel失敗：{e}")
            return False
            
    def _grade_single_file(self, submission_path):
        """批改單一檔案（用於並行處理）"""
        reports_dir = "grading_reports"
        
        # 批改作業
        result = self.grade_submission(submission_path)
        
        # 生成報告檔名
        py_file = os.path.basename(submission_path)
        report_filename = py_file.replace('.py', '_report.md')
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
        
        python_files = [f for f in os.listdir(self.submissions_dir) if f.endswith('.py')]
        
        if not python_files:
            print("沒有找到任何 Python 作業檔案")
            return
            
        print(f"找到 {len(python_files)} 個作業檔案")
        print("=" * 50)
        
        # 準備文件路徑列表
        file_paths = [os.path.join(self.submissions_dir, py_file) for py_file in python_files]
        
        # 使用並行處理或順序處理
        if self.parallel_enabled:
            print(f"🚀 啟用並行模式，使用 {self.model_pool.size()} 個AI模型實例")
            self.results = self.grade_submissions_parallel(file_paths, self._grade_single_file)
        else:
            print("📝 使用順序處理模式")
            self.results = self._grade_submissions_sequential(file_paths, self._grade_single_file)
            
        print(f"\n批改完成！所有報告已儲存在 {reports_dir} 資料夾中")
        
        # 如果需要匯出Excel
        if export_excel:
            print("\n正在匯出Excel總表...")
            self.export_to_excel()

if __name__ == "__main__":
    # 記錄開始時間
    start_time = time.time()
    
    # 建立批改系統實例
    judge = PythonCodeJudge()
    
    # 批改所有作業並匯出Excel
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