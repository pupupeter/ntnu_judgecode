#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
檔案類型分析程式
分析 downloaded_files_from_drive 目錄中的檔案類型並統計數量
"""

import os
import re
from collections import defaultdict

def analyze_file_types():
    """分析下載目錄中的檔案類型"""
    directory = "downloaded_files_from_drive"
    
    # 檢查目錄是否存在
    if not os.path.exists(directory):
        print(f"錯誤：找不到目錄 {directory}")
        return
    
    # 初始化計數器
    py_count = 0      # .py 檔案數量
    ipynb_count = 0   # .ipynb 檔案數量
    other_count = 0   # 其他檔案數量
    
    # 掃描目錄中的所有檔案
    try:
        files = os.listdir(directory)
        
        for filename in files:
            file_path = os.path.join(directory, filename)
            
            # 跳過目錄，只處理檔案
            if os.path.isfile(file_path):
                # 取得檔案副檔名（轉為小寫）
                _, ext = os.path.splitext(filename)
                ext = ext.lower()
                
                # 根據副檔名分類計數
                if ext == '.py':
                    py_count += 1
                elif ext == '.ipynb':
                    ipynb_count += 1
                else:
                    other_count += 1
        
        # 計算總檔案數
        total_count = py_count + ipynb_count + other_count
        
        # 輸出結果
        print("=" * 40)
        print("檔案類型統計結果")
        print("=" * 40)
        print(f"Python 檔案 (.py):     {py_count:3d} 個")
        print(f"Jupyter 筆記本 (.ipynb): {ipynb_count:3d} 個")
        print(f"其他檔案:              {other_count:3d} 個")
        print("-" * 40)
        print(f"總檔案數:              {total_count:3d} 個")
        print("=" * 40)
        
        # 顯示百分比
        if total_count > 0:
            print("檔案類型分佈比例:")
            print(f"Python 檔案:     {py_count/total_count*100:5.1f}%")
            print(f"Jupyter 筆記本: {ipynb_count/total_count*100:5.1f}%")
            print(f"其他檔案:       {other_count/total_count*100:5.1f}%")
            print("=" * 40)
        
    except OSError as e:
        print(f"讀取目錄時發生錯誤: {e}")
        

def parse_student_info(filename):
    """從檔名中解析學生資訊"""
    # 移除檔案副檔名和括號重複標記
    base_filename = re.sub(r'\.[^.]*$', '', filename)  # 移除副檔名
    base_filename = re.sub(r'\([^)]*\)', '', base_filename).strip()  # 移除括號內容
    
    # 提取所有中文字詞
    chinese_words = re.findall(r'[\u4e00-\u9fff]+', base_filename)
    
    if not chinese_words:
        return None, None, None
    
    # 學校關鍵字
    school_keywords = ['高中', '高工', '高商', '附農', '附中', '大學', '中學', '國中', '小學', 
                       '科大', '技術學院', '實驗', '女中', '男中', '工商', '家商', '農工', '南工']
    
    # 常見學校簡稱
    school_abbreviations = ['港工', '南工', '北工', '中工', '成工', '松農', '興農', '大安']
    
    # 非學生姓名的關鍵字（班級、科系等）
    non_name_keywords = ['資訊', '機電', '土木', '電子', '化工', '建築', '商業', '會計', 
                        '觀光', '餐飲', '美容', '幼保', '護理', '甲', '乙', '丙']
    
    # 建構學校名稱
    school = ""
    for i, word in enumerate(chinese_words):
        if any(keyword in word for keyword in school_keywords) or word in school_abbreviations:
            # 包含前面的地區名稱
            if i > 0 and len(chinese_words[i-1]) <= 4:  # 前面可能是地區名
                school = chinese_words[i-1] + word
            else:
                school = word
            break
        elif not school and len(word) <= 4:  # 可能是地區名
            continue
    
    # 尋找學生姓名
    # 優先從 "-" 後面的部分尋找中文姓名
    student_name = ""
    if " - " in base_filename:
        after_dash = base_filename.split(" - ")[1]
        # 在 "-" 後面找中文姓名
        names_after_dash = re.findall(r'[\u4e00-\u9fff]{2,4}', after_dash)
        for name in names_after_dash:
            if (not any(keyword in name for keyword in school_keywords) and
                not any(keyword in name for keyword in non_name_keywords) and
                name not in school):
                student_name = name
                break
    
    # 如果還沒找到姓名，在整個檔名中尋找
    if not student_name:
        for word in chinese_words:
            if (2 <= len(word) <= 4 and 
                not any(keyword in word for keyword in school_keywords) and
                not any(keyword in word for keyword in non_name_keywords) and
                word not in school):
                student_name = word
                break
    
    # 提取學號 (數字序列，通常在檔名後半部)
    student_id = ""
    # 先嘗試在 "-" 後面找學號
    if " - " in base_filename:
        after_dash = base_filename.split(" - ")[1]
        numbers = re.findall(r'\d+', after_dash)
        if numbers:
            # 優先選擇長度3位數以上的數字作為學號
            long_numbers = [n for n in numbers if len(n) >= 3]
            if long_numbers:
                student_id = max(long_numbers, key=len)
            else:
                student_id = max(numbers, key=len)
    
    # 如果沒找到，嘗試在整個檔名中找
    if not student_id:
        numbers = re.findall(r'\d+', base_filename)
        if numbers:
            # 優先選擇長度3位數以上的數字作為學號
            long_numbers = [n for n in numbers if len(n) >= 3]
            if long_numbers:
                student_id = max(long_numbers, key=len)
            else:
                student_id = max(numbers, key=len)
    
    return school.strip(), student_id.strip(), student_name.strip()


def analyze_duplicate_submissions():
    """分析重複繳交的學生 - 基於學校+學號+姓名組合"""
    directory = "downloaded_files_from_drive"
    
    # 檢查目錄是否存在
    if not os.path.exists(directory):
        print(f"錯誤：找不到目錄 {directory}")
        return
    
    try:
        files = os.listdir(directory)
        files = [f for f in files if os.path.isfile(os.path.join(directory, f))]
        
        # 儲存學生資訊和對應檔案
        student_files = defaultdict(list)
        
        print("\n" + "=" * 50)
        print("重複繳交分析 (基於學校+學號+姓名)")
        print("=" * 50)
        
        # 解析每個檔案的學生資訊
        for filename in files:
            school, student_id, student_name = parse_student_info(filename)
            
            # 只有當三個資訊都存在時才進行分析
            if school and student_id and student_name:
                # 建立唯一學生識別碼
                unique_key = f"{school}#{student_id}#{student_name}"
                student_files[unique_key].append(filename)
        
        # 顯示重複繳交的學生
        duplicate_count = 0
        total_duplicate_files = 0
        
        print("\n👥 重複繳交的學生:")
        print("-" * 40)
        
        for unique_key, file_list in student_files.items():
            if len(file_list) > 1:
                school, student_id, student_name = unique_key.split('#')
                
                print(f"\n👤 {school} - {student_name} ({student_id})")
                print(f"   共 {len(file_list)} 個檔案:")
                
                for i, fname in enumerate(file_list, 1):
                    # 顯示檔名，如果太長則截斷
                    display_name = fname[:70] + "..." if len(fname) > 70 else fname
                    print(f"   {i}. {display_name}")
                
                duplicate_count += 1
                total_duplicate_files += len(file_list) - 1  # 扣除原始檔案
        
        if duplicate_count == 0:
            print("✅ 無重複繳交的學生")
        
        # 統計總結
        print("\n" + "=" * 50)
        print("重複統計總結")
        print("=" * 50)
        print(f"📊 重複繳交的學生人數: {duplicate_count}")
        print(f"📊 重複的檔案數量: {total_duplicate_files}")
        print(f"📊 總檔案數: {len(files)}")
        print(f"📊 成功解析學生資訊的檔案: {len([f for f in files if parse_student_info(f)[0]])}")
        
        if len(files) > 0:
            duplicate_rate = total_duplicate_files / len(files) * 100
            print(f"📊 重複檔案比例: {duplicate_rate:.1f}%")
            
            parsed_rate = len([f for f in files if parse_student_info(f)[0]]) / len(files) * 100
            print(f"📊 檔名解析成功率: {parsed_rate:.1f}%")
        
        print("=" * 50)
        
    except OSError as e:
        print(f"讀取目錄時發生錯誤: {e}")

if __name__ == "__main__":
    # 執行檔案類型分析
    analyze_file_types()
    
    # 執行重複繳交分析
    analyze_duplicate_submissions()