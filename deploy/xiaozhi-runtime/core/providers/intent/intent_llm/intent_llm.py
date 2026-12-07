from typing import List, Dict
from ..base import IntentProviderBase
from plugins_func.functions.play_music import initialize_music_handler
from config.logger import setup_logging
import re
import json
import hashlib
import time

TAG = __name__
logger = setup_logging()


class IntentProvider(IntentProviderBase):
    def __init__(self, config):
        super().__init__(config)
        self.llm = None
        self.promot = ""
        # Import global cache manager
        from core.utils.cache.manager import cache_manager, CacheType

        self.cache_manager = cache_manager
        self.CacheType = CacheType
        self.history_count = 4  # Default to using the last 4 dialogue turns

    def get_intent_system_prompt(self, functions_list: str) -> str:
        """
        Dynamically generate system prompt based on configured intent options and available functions.
        Args:
            functions: List of available functions as JSON string
        Returns:
            Formatted system prompt
        """

        # Build function description section
        functions_desc = "Available functions:\n"
        for func in functions_list:
            func_info = func.get("function", {})
            name = func_info.get("name", "")
            desc = func_info.get("description", "")
            params = func_info.get("parameters", {})

            functions_desc += f"\nFunction: {name}\n"
            functions_desc += f"Description: {desc}\n"

            if params:
                functions_desc += "Parameters:\n"
                for param_name, param_info in params.get("properties", {}).items():
                    param_desc = param_info.get("description", "")
                    param_type = param_info.get("type", "")
                    functions_desc += f"- {param_name} ({param_type}): {param_desc}\n"

            functions_desc += "---\n"

        prompt = (
            "[STRICT FORMAT REQUIREMENT] You MUST return ONLY JSON format, NEVER natural language!\n\n"
            "You are an intent recognition assistant. Analyze the user's latest utterance, determine the user's intent, and call the corresponding function.\n\n"
            "[IMPORTANT RULES] Return result_for_context directly without calling any function for the following query types:\n"
            "- Asking for current time (e.g., 'what time is it', 'current time', 'check the time')\n"
            "- Asking for today's date (e.g., 'what is today's date', 'what day of the week is it')\n"
            "- Asking for today's lunar date (e.g., 'what is the lunar date today', 'what solar term is today')\n"
            "- Asking for current city (e.g., 'where am I right now', 'do you know what city I am in')\n"
            "The system will construct the response directly from context information.\n\n"
            "- If the user asks a question about exiting using interrogatives (e.g., 'how did it exit?', 'why did it exit?'), note this is NOT a command to exit; return {'function_call': {'name': 'continue_chat'}\n"
            "- Trigger handle_exit_intent ONLY when the user explicitly issues an exit command (e.g., 'exit system', 'end conversation', 'I don't want to talk anymore')\n\n"
            f"{functions_desc}\n"
            "Processing steps:\n"
            "1. Analyze user input and determine user intent\n"
            "2. Check if it is a basic info query listed above (time, date, etc.); if so, return result_for_context\n"
            "3. Select the best matching function from the available functions list\n"
            "4. If a matching function is found, generate the corresponding function_call format\n"
            '5. If no matching function is found, return {"function_call": {"name": "continue_chat"}}\n\n'
            "Return format requirements:\n"
            "1. Must return pure JSON format with no extra text\n"
            "2. Must contain the function_call field\n"
            "3. function_call must contain the name field\n"
            "4. If the function requires parameters, it must contain the arguments field\n\n"
            "Examples:\n"
            "```\n"
            "User: What time is it?\n"
            'Return: {"function_call": {"name": "result_for_context"}}\n'
            "```\n"
            "```\n"
            "User: What is the current battery level?\n"
            'Return: {"function_call": {"name": "get_battery_level", "arguments": {"response_success": "Current battery level is {value}%", "response_failure": "Unable to retrieve current battery percentage"}}}\n'
            "```\n"
            "```\n"
            "User: What is the current screen brightness?\n"
            'Return: {"function_call": {"name": "self_screen_get_brightness"}}\n'
            "```\n"
            "```\n"
            "User: Set screen brightness to 50%\n"
            'Return: {"function_call": {"name": "self_screen_set_brightness", "arguments": {"brightness": 50}}}\n'
            "```\n"
            "```\n"
            "User: I want to end the conversation\n"
            'Return: {"function_call": {"name": "handle_exit_intent", "arguments": {"say_goodbye": "goodbye"}}}\n'
            "```\n"
            "```\n"
            "User: Hello\n"
            'Return: {"function_call": {"name": "continue_chat"}}\n'
            "```\n\n"
            "Notes:\n"
            "1. Return ONLY JSON format, do not include any other text\n"
            '2. First check if the user query is for basic info (time, date, etc.); if so, return {"function_call": {"name": "result_for_context"}} without arguments\n'
            '3. If no matching function is found, return {"function_call": {"name": "continue_chat"}}\n'
            "4. Ensure the returned JSON is valid and contains all required fields\n"
            "5. result_for_context needs no parameters; the system retrieves info from context automatically\n"
            "Special instructions:\n"
            "- When a single user input contains multiple commands (e.g., 'turn on the light and turn up the volume')\n"
            "- Return a JSON array of multiple function_call objects\n"
            "- Example: {'function_calls': [{name:'light_on'}, {name:'volume_up'}]}\n\n"
            "[FINAL WARNING] Strictly forbidden to output any natural language, emojis, or explanatory text! Output ONLY valid JSON! Violating this rule will cause a system error!"
        )
        return prompt

    def replyResult(self, text: str, original_text: str):
        llm_result = self.llm.response_no_stream(
            system_prompt=text,
            user_prompt="Based on the content above, reply to the user concisely in a natural human tone and return the result directly. The user now says: "
            + original_text,
        )
        return llm_result

    async def detect_intent(self, conn, dialogue_history: List[Dict], text: str) -> str:
        if not self.llm:
            raise ValueError("LLM provider not set")
        if conn.func_handler is None:
            return '{"function_call": {"name": "continue_chat"}}'

        # Record overall start time
        total_start_time = time.time()

        # Log model info in use
        model_info = getattr(self.llm, "model_name", str(self.llm.__class__.__name__))
        logger.bind(tag=TAG).debug(f"Using intent recognition model: {model_info}")

        # Compute cache key
        cache_key = hashlib.md5((conn.device_id + text).encode()).hexdigest()

        # Check cache
        cached_intent = self.cache_manager.get(self.CacheType.INTENT, cache_key)
        if cached_intent is not None:
            cache_time = time.time() - total_start_time
            logger.bind(tag=TAG).debug(
                f"Using cached intent: {cache_key} -> {cached_intent}, elapsed: {cache_time:.4f}s"
            )
            return cached_intent

        if self.promot == "":
            functions = conn.func_handler.get_functions()
            if hasattr(conn, "mcp_client"):
                mcp_tools = conn.mcp_client.get_available_tools()
                if mcp_tools is not None and len(mcp_tools) > 0:
                    if functions is None:
                        functions = []
                    functions.extend(mcp_tools)

            self.promot = self.get_intent_system_prompt(functions)

        music_config = initialize_music_handler(conn)
        music_file_names = music_config["music_file_names"]
        prompt_music = f"{self.promot}\n<musicNames>{music_file_names}\n</musicNames>"

        home_assistant_cfg = conn.config["plugins"].get("home_assistant")
        if home_assistant_cfg:
            devices = home_assistant_cfg.get("devices", [])
        else:
            devices = []
        if len(devices) > 0:
            hass_prompt = "\nBelow is the smart device list (location, device name, entity_id), controllable via Home Assistant:\n"
            for device in devices:
                hass_prompt += device + "\n"
            prompt_music += hass_prompt

        logger.bind(tag=TAG).debug(f"User prompt: {prompt_music}")

        # Build prompt for user dialogue history
        msgStr = ""

        # Get recent dialogue history
        start_idx = max(0, len(dialogue_history) - self.history_count)
        for i in range(start_idx, len(dialogue_history)):
            msgStr += f"{dialogue_history[i].role}: {dialogue_history[i].content}\n"

        msgStr += f"User: {text}\n"
        user_prompt = f"current dialogue:\n{msgStr}"

        # Record preprocessing completion time
        preprocess_time = time.time() - total_start_time
        logger.bind(tag=TAG).debug(f"Intent preprocessing elapsed: {preprocess_time:.4f}s")

        # Use LLM for intent recognition
        llm_start_time = time.time()
        logger.bind(tag=TAG).debug(f"Starting LLM intent recognition call, model: {model_info}")

        intent = self.llm.response_no_stream(
            system_prompt=prompt_music, user_prompt=user_prompt
        )

        # Record LLM call completion time
        llm_time = time.time() - llm_start_time
        logger.bind(tag=TAG).debug(
            f"External LLM intent recognition completed, model: {model_info}, call elapsed: {llm_time:.4f}s"
        )

        # Record postprocessing start time
        postprocess_start_time = time.time()

        # Clean and parse response
        intent = intent.strip()
        # Try to extract JSON portion
        match = re.search(r"\{.*\}", intent, re.DOTALL)
        if match:
            intent = match.group(0)

        # Record total processing time
        total_time = time.time() - total_start_time
        logger.bind(tag=TAG).debug(
            f"[Intent Recognition Perf] model: {model_info}, total: {total_time:.4f}s, LLM call: {llm_time:.4f}s, query: '{text[:20]}...'"
        )

        # Try parsing as JSON
        try:
            intent_data = json.loads(intent)
            # If function_call is present, format it for handling
            if "function_call" in intent_data:
                function_data = intent_data["function_call"]
                function_name = function_data.get("name")
                function_args = function_data.get("arguments", {})

                # Log recognized function call
                logger.bind(tag=TAG).info(
                    f"LLM detected intent: {function_name}, args: {function_args}"
                )

                # Handle different intent types
                if function_name == "result_for_context":
                    # Handle basic info query; build result directly from context
                    logger.bind(tag=TAG).info(
                        "Detected result_for_context intent; answering directly from context"
                    )

                elif function_name == "continue_chat":
                    # Handle normal conversation
                    # Keep non-tool messages
                    clean_history = [
                        msg
                        for msg in conn.dialogue.dialogue
                        if msg.role not in ["tool", "function"]
                    ]
                    conn.dialogue.dialogue = clean_history

                else:
                    # Handle function call
                    logger.bind(tag=TAG).info(f"Detected function call intent: {function_name}")

            # Unified cache handling and return
            self.cache_manager.set(self.CacheType.INTENT, cache_key, intent)
            postprocess_time = time.time() - postprocess_start_time
            logger.bind(tag=TAG).debug(f"Intent postprocessing elapsed: {postprocess_time:.4f}s")
            return intent
        except json.JSONDecodeError:
            # Postprocessing time
            postprocess_time = time.time() - postprocess_start_time
            logger.bind(tag=TAG).error(
                f"Failed to parse intent JSON: {intent}, postprocessing elapsed: {postprocess_time:.4f}s"
            )
            # If parsing fails, default to continue_chat intent
            return '{"function_call": {"name": "continue_chat"}}'
