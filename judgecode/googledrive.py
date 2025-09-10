import os
import io
import zipfile
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from googleapiclient.errors import HttpError

# --- 本地端身份驗證設定 ---
# 這是您從 Google Cloud Console 下載的 client_secret.json 檔案的路徑
# 請確保此檔案與您的 Python 腳本位於同一目錄，或提供正確的完整路徑
CLIENT_SECRET_FILE = 'client_secret_505122127507-sotplspcsehi6gpiem69s86alv5a0132.apps.googleusercontent.com.json'

# 儲存用戶憑證的檔案，首次授權後會自動生成
TOKEN_FILE = 'token.json'

# 定義您應用程式所需的 Google API 範圍 (Scopes)
# 'https://www.googleapis.com/auth/drive' 允許讀取和寫入 Google Drive 中的所有檔案
# 如果您只需要讀取，可以使用 'https://www.googleapis.com/auth/drive.readonly'
SCOPES = ['https://www.googleapis.com/auth/drive.readonly']

# 1. 進行身份驗證
# 檢查是否存在已儲存的憑證檔案
creds = None
if os.path.exists(TOKEN_FILE):
    creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

# 如果沒有有效的憑證，或者憑證已過期，則進行新的授權流程
if not creds or not creds.valid:
    if creds and creds.expired and creds.refresh_token:
        # 如果憑證過期但有刷新令牌，則嘗試刷新憑證
        creds.refresh(Request())
    else:
        # 如果沒有憑證或無法刷新，則啟動新的 OAuth 2.0 流程
        # 這會打開一個瀏覽器視窗，要求您登錄 Google 帳戶並授權
        print("正在啟動瀏覽器進行身份驗證。請在瀏覽器中完成授權。")
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
        creds = flow.run_local_server(port=0) # port=0 會自動選擇一個可用的埠

    # 將新獲取或刷新的憑證儲存到檔案中，以便下次使用
    with open(TOKEN_FILE, 'w') as token:
        token.write(creds.to_json())
    print("身份驗證完成，憑證已儲存到 token.json。")

# 2. 建立 Google Drive 服務物件
# 使用 Google Drive API v3
drive_service = build('drive', 'v3', credentials=creds) # 使用獲取的憑證建立 Google Drive API v3 的服務物件

# # 3. 範例操作：上傳一個檔案到 Google Drive
# print("\n上傳一個檔案到 Google Drive:")
# try:
#     # 創建一個本地臨時文件來模擬上傳
#     temp_file_path = 'temp_upload_file.txt'
#     with open(temp_file_path, 'w', encoding='utf-8') as f: # 指定 encoding 以避免編碼問題
#         f.write("這是從本地端使用 Drive API 上傳的檔案。")

#     # 定義檔案的元資料，例如檔案名稱
#     file_metadata = {'name': 'UploadedFromLocalAPI.txt'}
#     # 建立 MediaFileUpload 物件，指定本地檔案路徑和 MIME 類型
#     media = MediaFileUpload(temp_file_path, mimetype='text/plain')
#     # 調用 Drive API 的 files().create() 方法來上傳檔案
#     # body: 檔案的元資料
#     # media_body: 檔案的內容
#     # fields='id': 只返回上傳檔案的 ID
#     uploaded_file = drive_service.files().create(body=file_metadata,
#                                         media_body=media,
#                                         fields='id').execute()
#     print(f"檔案 ID: {uploaded_file.get('id')} 上傳成功！")

#     # 清理臨時文件
#     os.remove(temp_file_path)

# except HttpError as error:
#     print(f"發生錯誤: {error}") # 捕獲並印出任何 HTTP 錯誤

# 5. 範例操作：下載一個檔案從 Google Drive 並打包成 ZIP
print("\n從特定 Google Drive 資料夾下載檔案並壓縮它們:")

# 請在此處輸入您要下載的 Google Drive 資料夾 ID
# 您可以在 Google Drive 網址中找到資料夾 ID，例如：
# https://drive.google.com/drive/folders/YOUR_FOLDER_ID_HERE
folder_id = input("請輸入要下載的 Google Drive 資料夾 ID: ")

# 定義一個資料夾來存放下載的檔案，然後再壓縮
download_dir = 'downloaded_files_from_drive'
os.makedirs(download_dir, exist_ok=True) # 如果資料夾不存在則創建它

try:
    # 搜尋指定資料夾內的所有檔案
    # 'q' 參數用於查詢，'mimeType != "application/vnd.google-apps.folder"' 排除子資料夾
    # 'parents in "{folder_id}"' 表示檔案的父資料夾是指定的 folder_id
    # 'fields' 參數用於指定返回的欄位，這裡需要檔案的 id 和 name
    query = f"'{folder_id}' in parents and mimeType != 'application/vnd.google-apps.folder'"
    results = drive_service.files().list(q=query, fields="files(id, name)").execute()
    files_in_folder = results.get('files', [])

    if not files_in_folder:
        print(f"在資料夾 ID: {folder_id} 中未找到任何檔案。")
    else:
        print(f"在資料夾中找到 {len(files_in_folder)} 個檔案。開始下載...")
        downloaded_file_paths = [] # 用於記錄下載檔案的本地路徑

        for file_item in files_in_folder:
            file_id = file_item['id']
            file_name = file_item['name']
            local_file_path = os.path.join(download_dir, file_name) # 組合本地下載路徑
            print(f"\n正在下載 '{file_name}' (ID: {file_id})...")

            try:
                request = drive_service.files().get_media(fileId=file_id)
                fh = io.BytesIO()
                downloader = MediaIoBaseDownload(fh, request)
                done = False
                while done is False:
                    status, done = downloader.next_chunk()
                    # print(f"下載進度 {int(status.progress() * 100)}%.") # 可以取消註解以查看進度

                # 將下載的內容寫入本地文件，存放到指定的下載資料夾中
                with open(local_file_path, 'wb') as f:
                    f.write(fh.getvalue())
                print(f"'{file_name}' 已成功下載到 '{local_file_path}'！")
                downloaded_file_paths.append(local_file_path) # 將下載的檔案路徑加入列表

            except HttpError as error:
                print(f"下載 '{file_name}' 時發生錯誤: {error}")
            except Exception as e:
                print(f"下載 '{file_name}' 時發生意外錯誤: {e}")

        # 壓縮所有下載的檔案
        if downloaded_file_paths:
            zip_file_name = f"google_drive_folder_{folder_id}_files.zip"
            print(f"\n正在創建 ZIP 壓縮檔: {zip_file_name}...")
            try:
                with zipfile.ZipFile(zip_file_name, 'w', zipfile.ZIP_DEFLATED) as zipf:
                    for file_path in downloaded_file_paths:
                        # 將檔案添加到 ZIP 檔案中，arcname 是在 ZIP 檔案中的名稱
                        # 這裡使用 os.path.basename(file_path) 確保 ZIP 內不會包含下載資料夾的路徑
                        zipf.write(file_path, arcname=os.path.basename(file_path))
                print(f"已成功創建 '{zip_file_name}'，包含 {len(downloaded_file_paths)} 個檔案。")
                print(f"ZIP 檔案位於腳本執行目錄下。")

                # 可選：清理下載的原始檔案資料夾
                # import shutil
                # shutil.rmtree(download_dir)
                # print(f"已清理臨時下載目錄: {download_dir}")

            except Exception as e:
                print(f"創建 ZIP 檔案時發生錯誤: {e}")
        else:
            print("沒有檔案被下載，因此沒有創建 ZIP 壓縮檔。")

except HttpError as error:
    print(f"列出資料夾中的檔案時發生錯誤: {error}")
except Exception as e:
    print(f"發生意外錯誤: {e}")
