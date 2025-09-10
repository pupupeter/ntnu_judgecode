import os
import subprocess
import sys
import ast
import difflib
import json
import re
from datetime import datetime
import google.generativeai as genai
import pandas as pd

# 設定 Gemini API
GEMINI_API_KEY = "AIzaSyBoEiBzzvDf9qrLkqlxyp2R6ZJ-iXGmlGo"
genai.configure(api_key=GEMINI_API_KEY)

# 建立 Gemini 模型
model = genai.GenerativeModel('gemini-1.5-flash')

class PythonCodeJudge:# answers的資料夾內的答案要依助教的答案為主。然後學生要批改的資料要放在downloaded_files_from_drive的資料夾內(要先用goolgedrive.py執行後學生的資料才會放進去)
    def __init__(self, answer_file="answers/ans01.py", submissions_dir="downloaded_files_from_drive"):
        self.answer_file = answer_file
        self.submissions_dir = submissions_dir
        self.base_score = 100
        self.syntax_error_penalty = 5
        self.logic_error_penalty = 5
        self.results = []  # 儲存所有批改結果
        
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
            # 使用Popen避免Python 3.13的subprocess.run內部threading問題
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
            
            # 處理編碼 - 嘗試多種編碼方式
            def safe_decode(data):
                if isinstance(data, str):
                    return data
                if isinstance(data, bytes):
                    # 嘗試多種編碼
                    for encoding in ['utf-8', 'cp950', 'big5', 'gbk', 'utf-16']:
                        try:
                            return data.decode(encoding)
                        except:
                            continue
                    # 如果都失敗，使用replace模式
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
        # 移除首尾空白並分行
        student_lines = student_output.strip().split('\n')
        answer_lines = answer_output.strip().split('\n')
        
        # 標準化每行的空白
        student_lines = [line.strip() for line in student_lines]
        answer_lines = [line.strip() for line in answer_lines]
        
        if student_lines == answer_lines:
            return True, []
        
        # 計算實際差異數量
        differences = []
        max_lines = max(len(student_lines), len(answer_lines))
        
        for i in range(max_lines):
            student_line = student_lines[i] if i < len(student_lines) else ""
            answer_line = answer_lines[i] if i < len(answer_lines) else ""
            
            if student_line != answer_line:
                differences.append(f"第{i+1}行: 期望'{answer_line}' 實際'{student_line}'")
        
        return False, differences
        
    def analyze_with_gemini(self, student_code, answer_code, execution_result):
        """使用 Gemini API 分析程式碼並提供建議"""
        prompt = f"""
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
            response = model.generate_content(prompt)
            return response.text
        except Exception as e:
            return f"Gemini API 分析失敗：{str(e)}"
            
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
            "Gemini分析": ""
        }
        
        # 讀取學生程式碼
        with open(submission_file, 'r', encoding='utf-8') as f:
            student_code = f.read()
            
        # 讀取標準答案
        with open(self.answer_file, 'r', encoding='utf-8') as f:
            answer_code = f.read()
            
        # 1. 檢查語法
        syntax_ok, syntax_error = self.check_syntax(submission_file)
        if not syntax_ok:
            result["扣分項目"].append(f"語法錯誤 (-{self.syntax_error_penalty}分)")
            result["錯誤訊息"].append(f"語法錯誤：{syntax_error}")
            result["總分"] -= self.syntax_error_penalty
            result["執行結果"] = "語法錯誤，無法執行"
            
            # 使用 Gemini 分析語法錯誤
            result["Gemini分析"] = self.analyze_with_gemini(
                student_code, answer_code, f"語法錯誤：{syntax_error}"
            )
            return result
            
        # 2. 執行程式碼
        student_success, student_error, student_output = self.execute_code(submission_file)
        answer_success, answer_error, answer_output = self.execute_code(self.answer_file)
        
        if not student_success:
            result["扣分項目"].append(f"執行錯誤 (-{self.logic_error_penalty}分)")
            result["錯誤訊息"].append(f"執行錯誤：{student_error}")
            result["總分"] -= self.logic_error_penalty
            result["執行結果"] = f"執行失敗：{student_error}"
        else:
            result["執行結果"] = f"執行成功\n輸出內容：\n{student_output}"
            
            # 3. 比較輸出
            if answer_success:
                outputs_match, differences = self.compare_outputs(student_output, answer_output)
                if not outputs_match:
                    logic_errors = len(differences)  # 實際差異行數
                    logic_errors = max(1, min(logic_errors, 10))  # 限制在1-10個錯誤之間
                    penalty = logic_errors * self.logic_error_penalty
                    result["扣分項目"].append(f"輸出結果不正確 ({logic_errors}處邏輯錯誤，-{penalty}分)")
                    result["總分"] -= penalty
                    result["錯誤訊息"].extend([f"輸出與標準答案不符："] + differences[:5])  # 最多顯示5個差異
                    
        # 4. 使用 Gemini 進行深度分析
        execution_info = result["執行結果"] + "\n" + "\n".join(result["錯誤訊息"])
        result["Gemini分析"] = self.analyze_with_gemini(student_code, answer_code, execution_info)
        
        # 確保分數不低於0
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
```
{result['執行結果']}
```

## AI 助教分析與建議

{result['Gemini分析']}

---

> 此報告由自動批改系統生成，使用 Gemini API 進行程式碼分析
"""
        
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
        
        return {
            '學生檔案': filename,
            '總分': result['總分'],
            '執行狀態': status,
            '批改時間': result['批改時間'],
            '扣分項目': deductions,
            '主要錯誤': main_error_text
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
                    column = [cell for cell in column]
                    
                    for cell in column:
                        try:
                            if len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    
                    adjusted_width = min(max_length + 2, 50)  # 最大寬度50
                    worksheet.column_dimensions[column[0].column_letter].width = adjusted_width
            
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
            
    def grade_all_submissions(self, export_excel=True):
        """批改所有作業並可選擇匯出Excel"""
        if not os.path.exists(self.submissions_dir):
            print(f"找不到作業資料夾：{self.submissions_dir}")
            return
            
        # 建立報告資料夾
        reports_dir = "grading_reports"
        os.makedirs(reports_dir, exist_ok=True)
        
        # 掃描所有 Python 檔案
        python_files = [f for f in os.listdir(self.submissions_dir) if f.endswith('.py')]
        
        if not python_files:
            print("沒有找到任何 Python 作業檔案")
            return
            
        print(f"找到 {len(python_files)} 個作業檔案")
        print("=" * 50)
        
        self.results = []  # 清空之前的結果
        
        for py_file in python_files:
            submission_path = os.path.join(self.submissions_dir, py_file)
            
            # 批改作業
            result = self.grade_submission(submission_path)
            self.results.append(result)  # 儲存結果
            
            # 生成報告檔名（將 .py 改為 _report.md）
            report_filename = py_file.replace('.py', '_report.md')
            report_path = os.path.join(reports_dir, report_filename)
            
            # 生成 Markdown 報告
            self.generate_markdown_report(result, report_path)
            
            print(f"✓ {py_file} - 分數：{result['總分']}/100")
            print(f"  報告已儲存至：{report_path}")
            print("-" * 50)
            
        print(f"\n批改完成！所有報告已儲存在 {reports_dir} 資料夾中")
        
        # 如果需要匯出Excel
        if export_excel:
            print("\n正在匯出Excel總表...")
            self.export_to_excel()

if __name__ == "__main__":
    # 建立批改系統實例
    judge = PythonCodeJudge()
    
    # 批改所有作業並匯出Excel
    judge.grade_all_submissions(export_excel=True)