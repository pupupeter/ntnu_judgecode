import openai

# 建立一個指向您本地 LM Studio 伺服器的客戶端
# 注意：
# 1. base_url 必須是 LM Studio 顯示的伺服器位址
# 2. api_key 不是必需的，但函式庫要求填寫，所以隨便填一個字串即可
client = openai.OpenAI(
    base_url="http://192.168.0.113:1234/v1",
    api_key="not-needed"
)

# 建立對話請求
completion = client.chat.completions.create(
  model="deepseek-r1-0528-qwen3-8b-mlx", # 使用實際可用的模型名稱
  messages=[
    {"role": "system", "content": "用繁體中文回答"},
    {"role": "user", "content": "請解釋壬辰倭亂?"}
  ],
  temperature=0.7,
  max_tokens=1024
)

# 印出模型的回應
print(completion)