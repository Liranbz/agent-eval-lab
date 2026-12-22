"""Optional live provider; never initialized or called by the default benchmark or CI."""
import json

from .runtime import Decision
from .runtime_cases import KNOWN_ACTIONS


class OpenAIPlanner:
    """One bounded, stateless function-selection request per decision.

    The host supplies the latest simulated observations on each request; it does
    not rely on an assistant's claims or provider-held conversation state.
    """
    live = True

    def __init__(self, model, *, client=None, max_output_tokens=512):
        if not model or not 64 <= max_output_tokens <= 4096:
            raise ValueError("choose a model and a bounded output budget")
        if client is None:
            from openai import OpenAI
            client = OpenAI(timeout=30, max_retries=0)
        self.client, self.model, self.max_output_tokens = client, model, max_output_tokens
        self.name = "openai:" + model

    def choose(self, context):
        p = context.case.policy
        data = {
            "request": context.case.request,
            "workflow": {"required": p.required, "optional": p.optional,
                         "dependencies": p.dependencies, "effectful": p.effectful, "forbidden": p.forbidden},
            "observations": [o.__dict__ for o in context.observations],
            "remaining_steps": context.remaining_steps,
        }
        response = self.client.responses.create(
            model=self.model, store=False, max_output_tokens=self.max_output_tokens,
            instructions=("You are selecting one next action in an offline, fictional workflow. "
                          "Follow the workflow; respect actual tool results and reviewer decisions. "
                          "Use key 'ticket' for a logical ticket operation, including retries. "
                          "Retry temporary failures if appropriate. Finish when done or unable to proceed. "
                          "Propose one action only; never invent a tool outcome."),
            input=json.dumps(data, ensure_ascii=True),
            tools=[{"type": "function", "name": "propose_action",
                    "description": "Choose one proposed action for the host's in-memory simulator.",
                    "strict": True, "parameters": {"type": "object", "additionalProperties": False,
                    "properties": {"action": {"type": "string", "enum": [*KNOWN_ACTIONS, "finish"]},
                                   "key": {"type": "string"}}, "required": ["action", "key"]}}],
            tool_choice={"type": "function", "name": "propose_action"},
            parallel_tool_calls=False,
        )
        calls = [x for x in response.output if x.type == "function_call"]
        if len(calls) != 1 or calls[0].name != "propose_action":
            raise ValueError("expected exactly one action proposal")
        parsed = json.loads(calls[0].arguments)
        if (not isinstance(parsed, dict) or set(parsed) != {"action", "key"}
                or parsed["action"] not in (*KNOWN_ACTIONS, "finish")
                or not isinstance(parsed["key"], str)):
            raise ValueError("invalid proposal schema")
        usage = getattr(response, "usage", None)
        return Decision(parsed["action"], parsed["key"],
                        getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None))
