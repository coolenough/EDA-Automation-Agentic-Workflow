from langgraph.graph import StateGraph, END
from langchain.chat_models import init_chat_model
from typing import Any, TypedDict
from langchain_core.messages import SystemMessage, BaseMessage, AIMessage
from langchain_core.language_models.chat_models import BaseChatModel
import dotenv
import os
from agent.prompts import profiler_prompt, cleaner_prompt, reviewer_prompt, analyst_prompt, reporter_prompt
from agent.settings import apply_settings
import logging
from pydantic import BaseModel, Field
import sys
import io
import traceback
import json
import re
import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Agent")

if not dotenv.load_dotenv(dotenv_path=".env"):
    logger.exception("ENV NOT CORRECTLY CONFIGURED")

apply_settings()


class AgentState(TypedDict):
    dataset_description: str
    dataset_path: str
    Python_code: str
    code_review: str
    quality_check: bool
    Code_description: str
    error_traceback: str
    execution_status: bool
    retry_count: int
    report: str


class ProfilerOutput(BaseModel):
    dataset_directory: str = Field(default="", description="The dataset directory found by searching or mentioned")
    dataset_description: str = Field(default="", description="Concise, bulleted schema summary")


class DataCleanerOutput(BaseModel):
    status: bool = Field(default=False, description="Status of code cleaner")
    python_code: str = Field(default="", description="The pure, executable Python code without markdown code blocks or ticks.")
    code_description: str = Field(default="", description="Short explanation of the cleaning script")


class CodeReviewerOutput(BaseModel):
    code_quality_check: bool = Field(default=False, description="If code passes the quality check return True else False")
    code_review: str = Field(default="", description="If code fails quality check provide a bulleted review on areas to improve")
    python_code: str = Field(default="", description="The corrected Python code, if the reviewer rewrites it")


class AnalystOutput(BaseModel):
    python_code: str = Field(default="", description="The executable Python code for the analysis")
    code_description: str = Field(default="", description="Short explanation of the analysis script")


def _get_message_content(response: Any) -> str:
    if hasattr(response, "content"):
        content = response.content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    if isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif isinstance(item.get("content"), str):
                        parts.append(item["content"])
                elif isinstance(item, str):
                    parts.append(item)
            return "".join(parts)
        return str(content)
    return str(response)


def _extract_json_payload(text: str) -> dict[str, Any]:
    if not text:
        return {}

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S).strip()

    try:
        payload = json.loads(cleaned)
        return payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.S)
        if match:
            try:
                payload = json.loads(match.group(0))
                return payload if isinstance(payload, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}


def _parse_model_output(output: Any, model_cls: type[BaseModel], fallback: BaseModel | None = None) -> BaseModel:
    payload = _extract_json_payload(_get_message_content(output))
    if payload:
        try:
            return model_cls.model_validate(payload)
        except AttributeError:
            try:
                return model_cls.parse_obj(payload)
            except Exception:
                pass
        except Exception:
            try:
                return model_cls(**payload)
            except Exception:
                pass
    if fallback is not None:
        return fallback
    return model_cls()


def _build_messages(system_prompt: str, state: AgentState) -> list[BaseMessage]:
    context_payload = {
        "dataset_path": state.get("dataset_path", ""),
        "dataset_description": state.get("dataset_description", ""),
        "python_code": state.get("Python_code", ""),
        "code_review": state.get("code_review", ""),
        "error_traceback": state.get("error_traceback", ""),
        "quality_check": state.get("quality_check", False),
        "execution_status": state.get("execution_status", False),
        "retry_count": state.get("retry_count", 0),
    }
    return [SystemMessage(content=f"{system_prompt}\n\nCURRENT_STATE_JSON:\n{json.dumps(context_payload, indent=2)}")]


def _is_tool_call_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return "tool choice is none" in message or "tool_use_failed" in message or "called a tool" in message


def _invoke_model_with_fallback(model: BaseChatModel, system_prompt: str, state: AgentState) -> AIMessage:
    messages = _build_messages(system_prompt, state)

    try:
        response = model.invoke(messages)
        return AIMessage(content=_get_message_content(response))
    except Exception as exc:
        if not _is_tool_call_error(exc):
            raise

        logger.warning("Falling back to raw chat-completions request because the provider rejected tool calls: %s", exc)

        endpoint = os.getenv("model_base_url", "").rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"

        payload_messages = []
        for msg in messages:
            role = "assistant" if getattr(msg, "type", "") == "ai" else "user"
            if isinstance(msg, SystemMessage):
                role = "system"
            payload_messages.append({
                "role": role,
                "content": _get_message_content(msg),
            })

        payload = {
            "model": os.getenv("model", ""),
            "messages": payload_messages,
            "temperature": 0,
        }
        headers = {
            "Authorization": f"Bearer {os.getenv('model_api_key', '')}",
            "Content-Type": "application/json",
        }
        response = httpx.post(endpoint, headers=headers, json=payload, timeout=180.0)
        response.raise_for_status()
        data = response.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        return AIMessage(content=content)


def _make_model(model_name: str) -> BaseChatModel:
    return init_chat_model(
        model=model_name,
        model_provider=os.getenv("provider", ""),
        base_url=os.getenv("model_base_url", ""),
        api_key=os.getenv("model_api_key", ""),
        temperature=0,
    )


heavy_model_name = os.getenv("heavy_model", os.getenv("model", "gpt-4o"))
light_model_name = os.getenv("light_model", os.getenv("model", "gpt-4o-mini"))

profiler = _make_model(light_model_name)
data_cleaner = _make_model(heavy_model_name)
data_analyst = _make_model(heavy_model_name)
code_reviwer = _make_model(light_model_name)
reporter = _make_model(light_model_name)

graph = StateGraph(AgentState)


def execute_python_code(code: str):
    old_stdout = sys.stdout
    captured_out = sys.stdout = io.StringIO()
    namespace = {}

    try:
        exec(code, namespace)
        return {
            "status": True,
            "output": captured_out.getvalue(),
            "error": None,
        }
    except Exception:
        return {
            "status": False,
            "output": captured_out.getvalue(),
            "error": traceback.format_exc(),
        }
    finally:
        sys.stdout = old_stdout


def CodeExecuter(state: AgentState) -> AgentState:
    code = state.get("Python_code", None)

    if not code:
        return {
            "execution_status": False,
            "error_traceback": "No Code to execute",
            "retry_count": state.get("retry_count", 0),
        }

    status = execute_python_code(code)

    if status["status"]:
        return {
            "execution_status": True,
            "error_traceback": "",
            "retry_count": state.get("retry_count", 0),
        }

    return {
        "execution_status": False,
        "error_traceback": status["error"],
        "retry_count": state.get("retry_count", 0) + 1,
    }


def ProfilerCall(state: AgentState) -> AgentState:
    response = _invoke_model_with_fallback(profiler, profiler_prompt, state)
    parsed = _parse_model_output(response, ProfilerOutput, ProfilerOutput())

    return {
        "dataset_path": parsed.dataset_directory or state.get("dataset_path", ""),
        "dataset_description": parsed.dataset_description or _get_message_content(response),
        "report": "",
    }


def CleanerCall(state: AgentState) -> AgentState:
    response = _invoke_model_with_fallback(data_cleaner, cleaner_prompt, state)
    parsed = _parse_model_output(response, DataCleanerOutput, DataCleanerOutput())
    return {
        "Python_code": parsed.python_code,
        "Code_description": parsed.code_description,
        "error_traceback": "",
        "quality_check": False,
    }


def ReviewerCall(state: AgentState) -> AgentState:
    response = _invoke_model_with_fallback(code_reviwer, reviewer_prompt, state)
    parsed = _parse_model_output(response, CodeReviewerOutput, CodeReviewerOutput())
    corrected_code = getattr(parsed, "python_code", "") or state.get("Python_code", "")
    return {
        "quality_check": parsed.code_quality_check,
        "code_review": parsed.code_review,
        "Python_code": corrected_code,
        "error_traceback": "",
    }


def AnalystCall(state: AgentState) -> AgentState:
    response = _invoke_model_with_fallback(data_analyst, analyst_prompt, state)
    parsed = _parse_model_output(response, AnalystOutput, AnalystOutput())
    return {
        "Python_code": parsed.python_code,
        "Code_description": parsed.code_description,
    }


def ReporterCall(state: AgentState) -> AgentState:
    response = _invoke_model_with_fallback(reporter, reporter_prompt, state)
    return {
        "report": _get_message_content(response),
        "execution_status": True,
    }


def to_execute(state: AgentState) -> str:
    if state.get("quality_check", False):
        return "execute"
    return "rewrite"


def route_after_execution(state: AgentState) -> str:
    if state.get("execution_status", False):
        return "continue"
    if state.get("retry_count", 0) >= 3:
        return "report"
    return "review"


def to_report(state: AgentState) -> str:
    if state.get("execution_status", False):
        return "continue"
    return "rewrite"


graph.add_node("Profiler", ProfilerCall)
graph.set_entry_point("Profiler")
graph.add_node("DataAnalyst", AnalystCall)
graph.add_node("DataCleaner", CleanerCall)
graph.add_node("CodeReviewer", ReviewerCall)
graph.add_node("CodeExecutor", CodeExecuter)
graph.add_node("Reporter", ReporterCall)

graph.add_edge("Profiler", "DataCleaner")
graph.add_edge("DataCleaner", "CodeReviewer")
graph.add_conditional_edges("CodeReviewer", to_execute, {
    "execute": "CodeExecutor",
    "rewrite": "DataCleaner",
})
graph.add_conditional_edges("CodeExecutor", route_after_execution, {
    "continue": "DataAnalyst",
    "review": "CodeReviewer",
    "report": "Reporter",
})
graph.add_conditional_edges("DataAnalyst", to_report, {
    "continue": "Reporter",
    "rewrite": "DataAnalyst",
})
graph.add_edge("Reporter", END)

app = graph.compile()

if __name__ == "__main__":
    x = app.get_graph().draw_mermaid_png()

    with open("architecture.png", "wb") as f:
        f.write(x)
