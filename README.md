# Personal Telegram Assistant Bot

This is your personal Telegram assistant in one main file:

```text
assistant_bot.py
```

It can save notes, set reminders, check CoinGecko, create TradingView links, calculate trading risk, search the web, search public X/Twitter pages, and use GPT if you later add an OpenAI API key.

## Files You Need To Know

```text
assistant_bot.py   The bot code
.env.example       Example settings file
.env               Your private settings file, created by you
requirements.txt   Python packages to install
Procfile           Tells Render/Railway how to run the bot
runtime.txt        Tells hosting platforms which Python version to use
assistant.db       Your notes/reminders database, created automatically
```

## Step 1: Create Your Telegram Bot

1. Open Telegram.
2. Search for `@BotFather`.
3. Start a chat with BotFather.
4. Send:

```text
/newbot
```

5. BotFather will ask for a display name. Example:

```text
My Personal Assistant
```

6. BotFather will ask for a username. It must end in `bot`. Example:

```text
my_private_assistant_123_bot
```

7. BotFather will give you a token. It looks like this:

```text
1234567890:AAExampleTokenHere
```

Keep that token private.

## Step 2: Set Up The Bot On Your Computer

Open Terminal and run:

```bash
cd "/Users/mac/Documents/telegram bot"
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Now open the `.env` file and put your BotFather token here:

```text
TELEGRAM_BOT_TOKEN=put_your_telegram_bot_token_here
```

Change it to something like:

```text
TELEGRAM_BOT_TOKEN=1234567890:AAExampleTokenHere
```

Do not add spaces around the `=`.

## Step 3: Run The Bot

In Terminal:

```bash
cd "/Users/mac/Documents/telegram bot"
source .venv/bin/activate
python assistant_bot.py
```

If it is running correctly, the Terminal will stay open. That is normal.

Now open Telegram, search for your bot username, and send:

```text
/start
```

Then send:

```text
/whoami
```

The bot will show your Telegram user ID.

## Step 4: Lock The Bot To Only You

Open `.env` again and find:

```text
ALLOWED_USER_IDS=
```

Put your Telegram user ID after the equals sign:

```text
ALLOWED_USER_IDS=123456789
```

Stop the bot in Terminal by pressing:

```text
Control + C
```

Start it again:

```bash
python assistant_bot.py
```

Now only your Telegram account can use it.

## Commands

```text
/start
/help
/whoami
/note watched BTC reaction at 65000 #trading
/notes BTC reaction
/remind 30m check BTC
/remind tomorrow 09:00 plan trades
/reminders
/coin bitcoin usd
/tv BTCUSDT
/risk 1000 1 65000 64000 68000
/ask explain liquidity sweep in simple terms
/web latest bitcoin ETF inflow
/x BTC sentiment
```

## API Keys

Required:

- `TELEGRAM_BOT_TOKEN`: needed to connect to Telegram.

Optional:

- `OPENAI_API_KEY`: enables `/ask`.
- `TAVILY_API_KEY`: makes `/web` more reliable.
- `X_BEARER_TOKEN`: uses the official X API for `/x`.

Without optional keys, the bot still works for reminders, notes, CoinGecko, TradingView links, risk calculations, and free basic web/X search.

## Hosting Option 1: Render Or Railway

Yes, you can host this on Render or Railway.

The normal beginner flow is:

```text
Your computer -> GitHub -> Render/Railway -> Telegram bot runs 24/7
```

GitHub is where your code is stored online. Render or Railway connects to that GitHub repo and runs the bot.

Important: do not upload your `.env` file to GitHub. Your `.env` contains private secrets.

### Step 1: Create A GitHub Account

Go to:

```text
https://github.com
```

Create an account if you do not have one.

### Step 2: Install Git On Your Mac

In Terminal:

```bash
git --version
```

If Git is not installed, your Mac will usually ask to install command line tools. Accept it.

### Step 3: Create A GitHub Repo

On GitHub:

1. Click `New repository`.
2. Name it something like:

```text
telegram-assistant-bot
```

3. Keep it private if you want.
4. Do not add a README from GitHub because you already have one here.
5. Click `Create repository`.

GitHub will show commands. You will use commands like these from your Mac.

### Step 4: Upload Your Code To GitHub

In Terminal:

```bash
cd "/Users/mac/Documents/telegram bot"
git init
git add .
git commit -m "Initial personal assistant bot"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/telegram-assistant-bot.git
git push -u origin main
```

Replace `YOUR_USERNAME` with your GitHub username.

If Git asks who you are, run:

```bash
git config --global user.name "Your Name"
git config --global user.email "your-email@example.com"
```

Then try the commit again.

## Deploy On Railway

Railway is usually simple for this kind of always-running bot.

1. Go to:

```text
https://railway.com
```

2. Sign in with GitHub.
3. Click `New Project`.
4. Choose `Deploy from GitHub repo`.
5. Select your bot repo.
6. Railway should detect it as a Python project.
7. Set the start command to:

```bash
python assistant_bot.py
```

8. Add environment variables in Railway:

```text
TELEGRAM_BOT_TOKEN=your_botfather_token
DATABASE_PATH=assistant.db
BOT_TIMEZONE=Africa/Lagos
ALLOWED_USER_IDS=your_telegram_user_id
```

Optional:

```text
OPENAI_API_KEY=your_openai_key
TAVILY_API_KEY=your_tavily_key
X_BEARER_TOKEN=your_x_bearer_token
```

9. Deploy.
10. Open Telegram and send `/start` to your bot.

## Deploy On Render

On Render, choose a background worker, not a normal web service.

1. Go to:

```text
https://render.com
```

2. Sign in with GitHub.
3. Click `New`.
4. Choose `Background Worker`.
5. Connect your GitHub repo.
6. Use these settings:

```text
Language: Python
Build Command: pip install -r requirements.txt
Start Command: python assistant_bot.py
```

7. Add environment variables:

```text
TELEGRAM_BOT_TOKEN=your_botfather_token
DATABASE_PATH=assistant.db
BOT_TIMEZONE=Africa/Lagos
ALLOWED_USER_IDS=your_telegram_user_id
```

8. Deploy.
9. Open Telegram and send `/start`.

## Which One Should You Pick?

For your first time, I recommend Railway first. It tends to be straightforward for a simple Python bot that just needs to stay running.

Render is also fine, but make sure you choose `Background Worker`. A Telegram polling bot is not a website, so it does not need a public web URL.

## Hosting Option 2: Ubuntu VPS

A VPS is just a computer in the cloud that stays on 24/7.

Good beginner choices:

- Hetzner
- DigitalOcean

For this bot, I recommend a small Ubuntu VPS because Telegram polling bots are simple to keep running there.

## Hosting On An Ubuntu VPS

### 1. Create A VPS

Create an Ubuntu server from your hosting provider. Choose the smallest plan. You will receive:

```text
IP address
username, usually root
password or SSH key
```

### 2. Connect To The Server

On your Mac Terminal:

```bash
ssh root@YOUR_SERVER_IP
```

Example:

```bash
ssh root@123.45.67.89
```

### 3. Install Python And Git

On the server:

```bash
apt update
apt install -y python3 python3-venv python3-pip git nano
```

### 4. Upload Your Bot Code

Simple first-time method:

On your Mac, from the bot folder:

```bash
scp -r "/Users/mac/Documents/telegram bot" root@YOUR_SERVER_IP:/root/telegram-bot
```

Then SSH into the server:

```bash
ssh root@YOUR_SERVER_IP
cd /root/telegram-bot
```

### 5. Install The Bot On The Server

On the server:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```

Put your Telegram token into `.env`, save, and exit.

In `nano`:

- Save: `Control + O`, then press `Enter`
- Exit: `Control + X`

### 6. Test The Bot

On the server:

```bash
source .venv/bin/activate
python assistant_bot.py
```

Open Telegram and send `/start`.

If it works, stop it with:

```text
Control + C
```

### 7. Keep It Running 24/7 With systemd

Create a service file:

```bash
nano /etc/systemd/system/telegram-assistant.service
```

Paste this:

```ini
[Unit]
Description=Personal Telegram Assistant Bot
After=network.target

[Service]
WorkingDirectory=/root/telegram-bot
ExecStart=/root/telegram-bot/.venv/bin/python /root/telegram-bot/assistant_bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Save and exit.

Start the bot:

```bash
systemctl daemon-reload
systemctl enable telegram-assistant
systemctl start telegram-assistant
```

Check if it is running:

```bash
systemctl status telegram-assistant
```

View logs:

```bash
journalctl -u telegram-assistant -f
```

## Important Notes

- Keep `.env` private.
- Do not share your Telegram bot token.
- `assistant.db` stores your reminders and notes.
- If you move servers later, copy `assistant.db` too.
- Your bot must be running somewhere for reminders to fire.
