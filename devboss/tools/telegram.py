"""Compatibility helpers for the Telegram integration."""

from devboss.config import DevbossConfig
from devboss.tools.telegram_bot import DevbossTelegramBot


def send_message(bot: DevbossTelegramBot, chat_id: int, text: str) -> None:
    bot.send_message(chat_id, text)


def start_bot(config: DevbossConfig) -> None:
    DevbossTelegramBot(config).start_polling()
