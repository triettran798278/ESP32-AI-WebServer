from abc import ABC, abstractmethod
from typing import List, Dict
from config.logger import setup_logging

TAG = __name__
logger = setup_logging()


class IntentProviderBase(ABC):
    def __init__(self, config):
        self.config = config

    def set_llm(self, llm):
        self.llm = llm
        # Get model name and type info
        model_name = getattr(llm, "model_name", str(llm.__class__.__name__))
        # Log more details
        logger.bind(tag=TAG).info(f"Intent recognition set LLM: {model_name}")

    @abstractmethod
    async def detect_intent(self, conn, dialogue_history: List[Dict], text: str) -> str:
        """
        Detect the intent of the user's latest utterance.
        Args:
            dialogue_history: List of dialogue history records, each containing role and content.
        Returns:
            Detected intent string, e.g.:
            - "continue_chat"
            - "end_chat"
            - "play_music <song_name>" or "play_random_music"
            - "query_weather <location>" or "query_weather [current_location]"
        """
        pass
