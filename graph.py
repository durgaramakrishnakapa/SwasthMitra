import logging
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import tools_condition

from agent.llm import get_llm
from agent.prompts import SYSTEM_PROMPT
from agent.state import AgentState
from config.settings import settings
from services.language import language_display_name, normalize_language
from services.memory import MemoryService
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)


class SwasthMitraGraph:
    """LangGraph agent with LLM-driven tool calling — no keyword routing."""

    def __init__(self) -> None:
        self.memory = MemoryService()
        self.llm = get_llm().bind_tools(ALL_TOOLS)
        self._tool_map = {t.name: t for t in ALL_TOOLS}

        workflow = StateGraph(AgentState)
        workflow.add_node("agent", self._agent_node)
        workflow.add_node("tools", self._tools_node)

        workflow.add_edge(START, "agent")
        workflow.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
        workflow.add_edge("tools", "agent")

        self.graph = workflow.compile()

    def _agent_node(self, state: AgentState) -> dict:
        context = self.memory.build_context_block(state["user_id"])
        reply_lang = normalize_language(
            state.get("user_language") or settings.DEFAULT_LANGUAGE
        )
        system = SystemMessage(
            content=SYSTEM_PROMPT.format(
                patient_context=context,
                reply_language_name=language_display_name(reply_lang),
            )
        )

        if state.get("media_url"):
            media_hint = HumanMessage(
                content=(
                    f"[System: user shared media type={state.get('media_type', 'media')} "
                    f"url={state['media_url']}. You MUST call analyze_medical_media with this url "
                    f"and media_type before answering.]"
                )
            )
            messages = [system, media_hint] + state["messages"]
        else:
            messages = [system] + state["messages"]

        logger.info("Agent thinking…")
        response = self.llm.invoke(messages)

        tool_calls = getattr(response, "tool_calls", None) or []
        if tool_calls:
            names = ", ".join(tc.get("name", "?") for tc in tool_calls)
            logger.info("Agent calling tools: %s", names)
        else:
            preview = self._content_to_text(response.content)[:160].replace("\n", " ")
            logger.info("Agent reply ready: %s", preview)

        return {"messages": [response]}

    def _tools_node(self, state: AgentState) -> dict:
        last = state["messages"][-1]
        outputs: list[ToolMessage] = []

        for call in last.tool_calls:
            name = call["name"]
            args = dict(call.get("args") or {})
            if name in (
                "trigger_emergency_alert",
                "call_family_contact",
                "generate_health_image",
                "save_patient_profile",
            ):
                args.setdefault("user_id", state["user_id"])

            tool = self._tool_map.get(name)
            if tool is None:
                result = f"Unknown tool: {name}"
                logger.warning("Unknown tool requested: %s", name)
            else:
                logger.info("Tool start: %s args=%s", name, {k: str(v)[:80] for k, v in args.items()})
                try:
                    result = tool.invoke(args)
                    logger.info("Tool done: %s (%s chars)", name, len(str(result)))
                except Exception as exc:
                    logger.error("Tool %s failed: %s", name, exc)
                    result = f"Tool error: {exc}"

            outputs.append(ToolMessage(content=str(result), tool_call_id=call["id"]))

        return {"messages": outputs}

    def run(
        self,
        user_input: str,
        user_id: str,
        media_url: str = "",
        media_type: str = "",
    ) -> dict:
        logger.info("──── New turn user=%s media=%s ────", user_id[-8:], bool(media_url))
        logger.info("User: %s", user_input[:200])

        history = self.memory.history_to_messages(user_id)
        messages = history + [HumanMessage(content=user_input)]

        result = self.graph.invoke(
            {
                "messages": messages,
                "user_id": user_id,
                "user_language": normalize_language(settings.DEFAULT_LANGUAGE),
                "media_url": media_url,
                "media_type": media_type,
                "generated_image_url": "",
                "emergency_triggered": False,
            },
            config={"recursion_limit": 8},
        )

        reply, image_url = self._extract_reply(result["messages"])
        reply = self._strip_asterisks(reply)
        self.memory.add_exchange(user_id, user_input, reply)

        if image_url:
            result["generated_image_url"] = image_url
            logger.info("Image attached: %s", image_url)

        result["reply"] = reply
        logger.info("Final reply (%s chars, image=%s)", len(reply), bool(image_url))
        return result

    @staticmethod
    def _strip_asterisks(text: str) -> str:
        if not text:
            return text
        text = re.sub(r"IMAGE_URL:\S+\s*", "", text)
        text = re.sub(r"https?://\S*generated/\S+", "", text, flags=re.IGNORECASE)
        text = re.sub(r"https?://\S*ngrok[^\s]*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"https?://\S+\.(?:png|jpg|jpeg|webp|gif)\S*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"\*(.+?)\*", r"\1", text)
        text = text.replace("*", "")
        text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
        patterns = [
            r"(?i)please remember that i am an ai[, ]*.*?(?:\n|$)",
            r"(?i)i am an ai[, ]*not a doctor.*?(?:\n|$)",
            r"(?i)i'?m an ai[, ]*not a doctor.*?(?:\n|$)",
            r"(?i)this is (?:for )?guidance only.*?(?:\n|$)",
            r"(?i)this (?:information )?is (?:for )?educational purposes.*?(?:\n|$)",
            r"(?i)not a substitute for (?:professional )?medical advice.*?(?:\n|$)",
            r"(?i)disclaimer\s*:.*?(?:\n|$)",
            r"(?i)i am not a (?:licensed )?doctor.*?(?:\n|$)",
            r"(?i)this is informational only.*?(?:\n|$)",
        ]
        for pat in patterns:
            text = re.sub(pat, "", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @staticmethod
    def _content_to_text(content) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("text"):
                    parts.append(item["text"])
                elif isinstance(item, str):
                    parts.append(item)
            return " ".join(parts)
        return str(content)

    @staticmethod
    def _extract_reply(messages: list) -> tuple[str, str]:
        image_url = ""
        for msg in messages:
            content = SwasthMitraGraph._content_to_text(getattr(msg, "content", "") or "")
            match = re.search(r"IMAGE_URL:(\S+)", content)
            if match:
                image_url = match.group(1)

        for msg in reversed(messages):
            if isinstance(msg, AIMessage) and msg.content and not getattr(msg, "tool_calls", None):
                text = SwasthMitraGraph._content_to_text(msg.content)
                text = re.sub(r"IMAGE_URL:\S+\s*", "", text).strip()
                return text, image_url

            if hasattr(msg, "type") and msg.type == "tool":
                content = SwasthMitraGraph._content_to_text(msg.content)
                clean = re.sub(r"IMAGE_URL:\S+\s*", "", content).strip()
                if clean:
                    return clean, image_url

        return (
            "Namaste 🙏 I'm Swasth Mitra. What health concern can I help you with today? 🩺",
            image_url,
        )
