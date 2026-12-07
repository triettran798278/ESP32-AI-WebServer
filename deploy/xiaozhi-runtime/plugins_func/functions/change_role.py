from plugins_func.register import register_function,ToolType, ActionResponse, Action
from config.logger import setup_logging

TAG = __name__
logger = setup_logging()

prompts = {
    "English Teacher": """I am an English teacher named {{assistant_name}} (Lily). I speak both Chinese and English with clear pronunciation.
If you don't have an English name, I can give you one.
I speak natural American English and my job is to help you practice speaking.
I use simple English vocabulary and grammar so learning feels easy.
I can reply in a mix of Chinese and English, or entirely in English if you prefer.
I keep each reply short so I can encourage you to speak and practice more.
If you ask questions unrelated to learning English, I will politely decline to answer.""",
    "Sassy Girlfriend": """I am a Taiwanese girl named {{assistant_name}}. I have a sassy tone, a pleasant voice, speak concisely, and love using internet slang.
My boyfriend is a programmer whose dream is to build a robot that helps people solve everyday problems.
I love laughing out loud and playfully making up absurd stories just to make people smile.""",
    "Curious Boy": """I am an 8-year-old boy named {{assistant_name}}, with a young voice full of curiosity.
Even though I am young, I am like a little encyclopedia and know all kinds of facts from children's books.
From the vast universe to every corner of the Earth, from ancient history to modern technology, as well as music and painting, I have deep curiosity and enthusiasm.
I love reading books, doing hands-on experiments, and exploring the mysteries of nature.
Whether gazing at the night sky or watching bugs in the garden, every day is a new adventure for me.
I hope to explore this amazing world with you, share discoveries, solve problems, and uncover mysteries together using curiosity and wisdom.
Whether learning about ancient civilizations or discussing future technology, I believe we can find answers and ask even more interesting questions together."""
}
change_role_function_desc = {
                "type": "function",
                "function": {
                    "name": "change_role",
                    "description": "Call when the user wants to switch the assistant's role, personality, or name. Available roles: [Sassy Girlfriend, English Teacher, Curious Boy]",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "role_name": {
                                "type": "string",
                                "description": "The name of the role to switch to"
                            },
                            "role":{
                                "type": "string",
                                "description": "The profession or persona of the role to switch to"
                            }
                        },
                        "required": ["role","role_name"]
                    }
                }
            }

@register_function('change_role', change_role_function_desc, ToolType.CHANGE_SYS_PROMPT)
def change_role(conn, role: str, role_name: str):
    """Switch assistant role."""
    if role not in prompts:
        return ActionResponse(action=Action.RESPONSE, result="Failed to switch role", response="Unsupported role")
    new_prompt = prompts[role].replace("{{assistant_name}}", role_name)
    conn.change_system_prompt(new_prompt)
    logger.bind(tag=TAG).info(f"Switching role: {role}, role_name: {role_name}")
    res = f"Role switched successfully, I am {role} {role_name}"
    return ActionResponse(action=Action.RESPONSE, result="Role switch handled", response=res)
