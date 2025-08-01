import telebot
from telebot import types
import sqlite3
import requests
import re
import csv
import os
import time
import traceback
from datetime import datetime, timedelta

# Telegram bot token and DeepSeek key
BOT_TOKEN = "7591691330:AAEX0UrWc5suYfI894EIubDJmNZ725zJTLE"
DEEPSEEK_API_KEY = "sk-6628963205c045f1abe1280ee2044e29"
DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"
ADMIN_CHAT_ID =  2143312958  # Replace with actual admin chat ID

bot = telebot.TeleBot(BOT_TOKEN)

# Initialize database
conn = sqlite3.connect("ielts_bot.db", check_same_thread=False)
cursor = conn.cursor()
cursor.execute('''
    CREATE TABLE IF NOT EXISTS user_responses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        student_name TEXT,
        task_type TEXT,
        essay TEXT,
        feedback TEXT,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )
''')
conn.commit()

# Dictionary to store user states
user_states = {}

def clean_markdown(text):
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*', r'\1', text)
    text = re.sub(r'#+\s?', '', text)
    return text.strip()

def split_long_message(message, max_length=4000):
    paragraphs = message.split('\n')
    chunks, current_chunk = [], ""
    for paragraph in paragraphs:
        if len(current_chunk) + len(paragraph) + 1 < max_length:
            current_chunk += paragraph + "\n"
        else:
            chunks.append(current_chunk)
            current_chunk = paragraph + "\n"
    if current_chunk:
        chunks.append(current_chunk)
    return chunks

def analyze_writing_with_deepseek(text, task_type):
    headers = {"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"}
    prompt = (
        f"You are a certified IELTS Writing examiner.\n"
        f"Evaluate the following IELTS {task_type} essay using official IELTS band descriptors.\n\n"
        f"Assess the essay based on these 4 criteria:\n"
        f"1. Task Response\n"
        f"2. Coherence and Cohesion\n"
        f"3. Lexical Resource\n"
        f"4. Grammatical Range and Accuracy\n\n"
        f"For each, provide:\n"
        f"- A brief explanation\n"
        f"- Band score out of 9\n\n"
        f"At the end, give:\n"
        f"- An overall band score (average of 4 categories)\n"
        f"- A corrected version of the essay with improved grammar, structure, and vocabulary.\n\n"
        f"Essay:\n{text}"
    )

    data = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7
    }

    try:
        response = requests.post(DEEPSEEK_API_URL, headers=headers, json=data, timeout=30)
        response.raise_for_status()
        result = response.json()
        return clean_markdown(result["choices"][0]["message"]["content"])
    except requests.exceptions.RequestException as e:
        print(f"API error: {e}")
        traceback.print_exc()
        return "Sorry, something went wrong while retrieving feedback. Try again soon."

def log_to_csv(student_name, task_type, essay, feedback):
    with open("ielts_submissions.csv", mode="a", newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow([student_name, task_type, essay, feedback, datetime.now()])

@bot.message_handler(commands=['start'])
def start(message):
    bot.reply_to(message, "Welcome to the IELTS Writing Feedback Bot! Use /task to begin submitting essays.")

@bot.message_handler(commands=['help'])
def help_command(message):
    help_text = (
        "This bot helps you practice your IELTS writing skills by providing band-level feedback and corrected versions.\n\n"
        "Commands:\n"
        "/task - Select Task 1 or Task 2\n"
        "/history - View your last 5 submissions\n"
        "/export - (Admin only) Download all submissions\n"
        "/report - Report a feedback issue"
    )
    bot.reply_to(message, help_text)

@bot.message_handler(commands=['task'])
def task_command(message):
    chat_id = message.chat.id

    if chat_id in user_states and user_states[chat_id].get("state") == "waiting_for_feedback":
        bot.send_message(chat_id, "Please wait for your feedback before submitting another response.")
        return

    markup = types.ReplyKeyboardMarkup(one_time_keyboard=True, resize_keyboard=True)
    markup.add(types.KeyboardButton("Task 1"), types.KeyboardButton("Task 2"))
    bot.send_message(chat_id, "Which IELTS task is this?", reply_markup=markup)
    user_states[chat_id] = {"state": "waiting_for_task_type"}

@bot.message_handler(commands=['history'])
def history_command(message):
    user_id = message.chat.id
    cursor.execute("SELECT task_type, essay, feedback, timestamp FROM user_responses WHERE user_id = ? ORDER BY timestamp DESC LIMIT 5", (user_id,))
    records = cursor.fetchall()

    if not records:
        bot.send_message(user_id, "No history found. Submit an essay first.")
        return

    history_text = "Your last 5 submissions:\n\n"
    for record in records:
        history_text += f"Task: {record[0]}\nEssay: {record[1][:50]}...\nFeedback: {record[2][:80]}...\nDate: {record[3]}\n\n"

    bot.send_message(user_id, history_text)

@bot.message_handler(commands=['export'])
def export_data(message):
    if message.chat.id != ADMIN_CHAT_ID:
        bot.send_message(message.chat.id, "Unauthorized access.")
        return

    try:
        with open("ielts_submissions.csv", "rb") as doc:
            bot.send_document(message.chat.id, doc)
    except Exception as e:
        bot.send_message(message.chat.id, f"Failed to export: {e}")

@bot.message_handler(commands=['report'])
def report_issue(message):
    bot.send_message(ADMIN_CHAT_ID, f"\ud83d\udcc1 Feedback issue reported:\nUser ID: {message.chat.id}\nMessage: {message.text}")
    bot.reply_to(message, "Thank you for reporting. The admin has been notified.")

@bot.message_handler(func=lambda message: True)
def handle_message(message):
    chat_id = message.chat.id
    text = message.text

    if chat_id in user_states:
        state = user_states[chat_id].get("state")

        if state == "waiting_for_task_type":
            if text.lower() in ["task 1", "task 2"]:
                user_states[chat_id]["state"] = "waiting_for_essay"
                user_states[chat_id]["task_type"] = text.title()
                bot.send_message(chat_id, "Okay, please send your essay.")
            else:
                bot.send_message(chat_id, "Invalid option. Please choose 'Task 1' or 'Task 2'. Use /task again to select.")
                del user_states[chat_id]

        elif state == "waiting_for_essay":
            last_time = user_states[chat_id].get("last_submission", datetime.min)
            if datetime.now() - last_time < timedelta(minutes=2):
                bot.send_message(chat_id, "Please wait 2 minutes before submitting again.")
                return

            student_name = f"user_{chat_id}"
            task_type = user_states[chat_id]["task_type"]
            essay_text = text
            user_states[chat_id]["state"] = "waiting_for_feedback"
            user_states[chat_id]["last_submission"] = datetime.now()

            bot.send_message(chat_id, "Analyzing your response. Please wait...")

            feedback = analyze_writing_with_deepseek(essay_text, task_type)
            feedback_chunks = split_long_message(feedback)
            for part in feedback_chunks:
                bot.send_message(chat_id, part, reply_markup=types.ReplyKeyboardRemove())

            cursor.execute("INSERT INTO user_responses (user_id, student_name, task_type, essay, feedback) VALUES (?, ?, ?, ?, ?)",
                           (chat_id, student_name, task_type, essay_text, feedback))
            conn.commit()

            log_to_csv(student_name, task_type, essay_text, feedback)

            del user_states[chat_id]

        elif state == "waiting_for_feedback":
            bot.send_message(chat_id, "Please wait for your feedback before submitting another response.")

    else:
        bot.send_message(chat_id, "Please use /task to begin submitting your essay.")

if __name__ == "__main__":
    while True:
        try:
            bot.polling(none_stop=True)
        except Exception as e:
            print(f"An error occurred: {e}")
            traceback.print_exc()
            time.sleep(15)
