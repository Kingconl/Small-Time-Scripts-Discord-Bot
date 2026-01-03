# Small Time Strawberries Discord Bot (SQLite Leaderboard)

A Discord bot for the **Small Time Strawberries** server that:
- Tracks a **Catacombs XP event** (start/end XP per guild member) and posts results
- Maintains the event leaderboard in **SQLite** (`leaderboard.db`)
- Periodically refreshes the event stats while the event is active
- Assigns Discord roles based on Catacombs XP thresholds

## Features

- **Event leaderboard (SQLite)**: stored in `leaderboard.db`
- **Event spreadsheet exports**:
  - Live snapshot: `STSCataEvent.xlsx`
  - Final export: `STSCataEventYYYYMMDD_HHMMSS.xlsx`
- **Auto updates**:
  - Every 30 minutes while event is active
  - Removes players who left the guild every 12h 15m while event is active
- **Role assignment**:
  - `Patch Picker`, `Strawberry Seedling`, `Strawbrawler` based on Catacombs XP

## Requirements

- Python 3.10+ (recommended 3.11+)
- Discord bot with privileged intents enabled:
  - Message Content Intent
  - Server Members Intent
  - Guild Scheduled Events Intent

## Install

```bash
pip install discord.py aiohttp python-dotenv pandas
