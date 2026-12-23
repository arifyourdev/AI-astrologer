import os
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv();

client = OpenAI(
    api_key=os.getenv("OPENAI_SECRET_KEY"),
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
)

response = client.chat.completions.create(
    model="gpt-6-luna",
    messages=[
        {   "role": "system",
            "content": "You are a helpful assistant."
        },
        {
            "role": "user",
            "content": "Explain to me how AI works"
        }
    ]
)

print(response.choices[0].message.content)