import os
from unittest.mock import patch, MagicMock
from pathlib import Path
from devboss.config import DevbossConfig, LLMConfig
from devboss.tools.telegram_bot import DevbossTelegramBot

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
@patch("urllib.request.urlretrieve")
@patch("litellm.transcription")
def test_voice_message_processing(mock_transcription, mock_urlretrieve, mock_call_api):
    base_config = DevbossConfig(llm=LLMConfig(enabled=True))
    base_config.telegram.allowed_chat_ids = [12345]
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/fake/project")
        
        def fake_call_api(method, payload=None):
            if method == "getFile":
                return {"ok": True, "result": {"file_path": "voice/file_123.ogg"}}
            return {"ok": True, "result": {"message_id": 999}}
            
        mock_call_api.side_effect = fake_call_api
        
        def fake_urlretrieve(url, filename):
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            with open(filename, "wb") as f:
                f.write(b"fake audio data")
                
        mock_urlretrieve.side_effect = fake_urlretrieve
        
        # Mock transcription result
        mock_transcription.return_value = MagicMock(text="fai un refactor del login")
        
        # Simulate voice message
        bot.process_update({
            "message": {
                "chat": {"id": 12345},
                "voice": {"file_id": "file_123"}
            }
        })
        
        # Verify transcription called
        mock_transcription.assert_called_once()
        
        # Verify pending run created
        assert 12345 in bot.pending_runs
        assert bot.pending_runs[12345].task == "fai un refactor del login"
