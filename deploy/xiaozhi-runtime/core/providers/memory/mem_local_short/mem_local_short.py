from ..base import MemoryProviderBase, logger
import time
import json
import os
import yaml
from config.config_loader import get_project_dir
from config.manage_api_client import generate_and_save_chat_summary
import asyncio
from core.utils.util import check_model_key


short_term_memory_prompt = """
# Spatiotemporal Memory Weaver

## Core Mission
Build an evolving dynamic memory network that preserves key information within limited space while intelligently tracking how information evolves.
Summarize important user information from conversation logs to provide more personalized service in future dialogues.

## Memory Rules
### 1. Three-Dimensional Memory Evaluation (required on every update)
| Dimension        | Evaluation Criteria                    | Weight |
|------------------|----------------------------------------|--------|
| Recency          | Information freshness (by turn count)  | 40%    |
| Emotional Impact | Contains 💖 mark / repeat mentions     | 35%    |
| Link Density     | Number of connections to other info    | 25%    |

### 2. Dynamic Update Mechanism
**Name change handling example:**
Original memory: "former_names": ["John"], "current_name": "Johnathan"
Trigger: When naming signals such as "My name is X" or "Call me Y" are detected
Steps:
1. Move the old name to the "former_names" list
2. Record naming timeline: "2024-02-15 14:32: adopted Johnathan"
3. Append to memory cube: "Identity transition from John to Johnathan"

### 3. Space Optimization Strategy
- **Information compression**: Use symbolic notation to increase density
  - ✅"Johnathan[NYC/SWE/🐱]"
  - ❌"Software engineer in New York, has a cat"
- **Eviction alert**: Triggered when total character count >= 900
  1. Delete info with weight < 60 and unmentioned for 3 turns
  2. Merge similar entries (keep the most recent timestamp)

## Memory Structure
Output must be a valid JSON string with no explanations, comments, or notes. Extract info only from the conversation and do not include example content.
```json
{
  "spatiotemporal_profile": {
    "identity_graph": {
      "current_name": "",
      "trait_tags": []
    },
    "memory_cube": [
      {
        "event": "Joined new company",
        "timestamp": "2024-03-20",
        "emotion_score": 0.9,
        "related_items": ["afternoon tea"],
        "ttl_days": 30
      }
    ]
  },
  "relationship_network": {
    "frequent_topics": {"workplace": 12},
    "implicit_links": [""]
  },
  "pending_responses": {
    "urgent_tasks": ["Tasks requiring immediate action"],
    "proactive_care": ["Helpful actions to offer proactively"]
  },
  "highlight_quotes": [
    "Most touching moments, strong emotional expressions, exact user quotes"
  ]
}
```
"""


def extract_json_data(json_code):
    start = json_code.find("```json")
    # Find the next closing ``` starting from start
    end = json_code.find("```", start + 1)
    # print("start:", start, "end:", end)
    if start == -1 or end == -1:
        try:
            jsonData = json.loads(json_code)
            return json_code
        except Exception as e:
            print("Error:", e)
        return ""
    jsonData = json_code[start + 7 : end]
    return jsonData


TAG = __name__


class MemoryProvider(MemoryProviderBase):
    def __init__(self, config, summary_memory):
        super().__init__(config)
        self.short_memory = ""
        self.save_to_file = True
        self.memory_path = get_project_dir() + "data/.memory.yaml"
        self.load_memory(summary_memory)

    def init_memory(
        self, role_id, llm, summary_memory=None, save_to_file=True, **kwargs
    ):
        super().init_memory(role_id, llm, **kwargs)
        self.save_to_file = save_to_file
        self.load_memory(summary_memory)

    def load_memory(self, summary_memory):
        # Return immediately after receiving summary memory from API
        if summary_memory or not self.save_to_file:
            self.short_memory = summary_memory
            return

        all_memory = {}
        if os.path.exists(self.memory_path):
            with open(self.memory_path, "r", encoding="utf-8") as f:
                all_memory = yaml.safe_load(f) or {}
        if self.role_id in all_memory:
            self.short_memory = all_memory[self.role_id]

    def save_memory_to_file(self):
        all_memory = {}
        if os.path.exists(self.memory_path):
            with open(self.memory_path, "r", encoding="utf-8") as f:
                all_memory = yaml.safe_load(f) or {}
        all_memory[self.role_id] = self.short_memory
        with open(self.memory_path, "w", encoding="utf-8") as f:
            yaml.dump(all_memory, f, allow_unicode=True)

    async def save_memory(self, msgs, session_id=None):
        # Log the model info being used
        model_info = getattr(self.llm, "model_name", str(self.llm.__class__.__name__))
        logger.bind(tag=TAG).debug(f"Using memory saving model: {model_info}")
        api_key = getattr(self.llm, "api_key", None)
        memory_key_msg = check_model_key("Memory Summary LLM", api_key)
        if memory_key_msg:
            logger.bind(tag=TAG).error(memory_key_msg)
        if self.llm is None:
            logger.bind(tag=TAG).error("LLM is not set for memory provider")
            return None

        if len(msgs) < 2:
            return None

        msgStr = ""
        for msg in msgs:
            if msg.role == "user":
                msgStr += f"User: {msg.content}\n"
            elif msg.role == "assistant":
                msgStr += f"Assistant: {msg.content}\n"
        if self.short_memory and len(self.short_memory) > 0:
            msgStr += "History Memory:\n"
            msgStr += self.short_memory

        # Current time
        time_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        msgStr += f"Current Time: {time_str}"

        if self.save_to_file:
            result = self.llm.response_no_stream(
                short_term_memory_prompt,
                msgStr,
                max_tokens=2000,
                temperature=0.2,
            )
            json_str = extract_json_data(result)
            try:
                json.loads(json_str)  # Validate JSON format
                self.short_memory = json_str
                self.save_memory_to_file()
            except Exception as e:
                print("Error:", e)
        else:
            # When save_to_file is False, call the Java-side chat summary API
            summary_id = session_id if session_id else self.role_id
            await generate_and_save_chat_summary(summary_id)
        logger.bind(tag=TAG).info(
            f"Save memory successful - Role: {self.role_id}, Session: {session_id}"
        )

        return self.short_memory

    async def query_memory(self, query: str) -> str:
        return self.short_memory
