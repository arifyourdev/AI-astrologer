import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()  # reads variables from .env into the environment

client = OpenAI(api_key=os.getenv("OPENAI_SECRET_KEY"))

# FEW-SHOT PROMPTING
# Instead of ONE example (one-shot), we give the model SEVERAL worked examples
# (usually 2-5) before the real question. With more examples the model can
# work out the *pattern* behind them, not just copy a single answer:
#   - the exact output format to use
#   - how the answers vary from one input to another
#   - what to do with edge cases (here: questions that aren't about geography)

messages = [
    # 1. Instructions: what the assistant should do
    {
        "role": "system",
        "content": "You answer geography questions in a fixed format.",
    },

    # 2. The examples. Each pair is: a sample question -> the ideal answer.

    # Example 1: a normal question about a capital
    {"role": "user", "content": "What is the capital of Japan?"},
    {
        "role": "assistant",
        "content": (
            "Country: Japan\n"
            "Capital: Tokyo\n"
            "Fun fact: Tokyo was called Edo until 1868."
        ),
    },

    # Example 2: the question is worded differently, the format stays the same
    {"role": "user", "content": "Tell me about Kenya"},
    {
        "role": "assistant",
        "content": (
            "Country: Kenya\n"
            "Capital: Nairobi\n"
            "Fun fact: Nairobi has a national park inside the city limits."
        ),
    },

    # Example 3: the question starts from a city, not a country
    {"role": "user", "content": "Which country is Lima in?"},
    {
        "role": "assistant",
        "content": (
            "Country: Peru\n"
            "Capital: Lima\n"
            "Fun fact: Lima is one of the driest capitals in the world."
        ),
    },

    # Example 4: an edge case. This shows the model how to handle a
    # question that is NOT about geography, so it doesn't make one up.
    {"role": "user", "content": "What's your favourite food?"},
    {
        "role": "assistant",
        "content": (
            "Country: n/a\n"
            "Capital: n/a\n"
            "Fun fact: I only answer geography questions. Try asking about a country!"
        ),
    },

    # 3. The real question
    {"role": "user", "content": "Who are you ?"},
]

response = client.chat.completions.create(
    model="gpt-6-luna",
    messages=messages,
)

print(response.choices[0].message.content)
