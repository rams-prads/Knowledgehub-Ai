from app.providers.gemini_provider import ChatTurn, GeminiProvider


class LLMService:

    _provider = None

    def __init__(self):

        # One client for the whole process.
        if LLMService._provider is None:
            LLMService._provider = GeminiProvider()

    @property
    def provider(self):

        return LLMService._provider

    def generate_answer(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
    ) -> str:

        return self.provider.generate(prompt, system=system, history=history)

    def generate_answer_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
    ):

        return self.provider.generate_stream(prompt, system=system, history=history)

    def generate_json(self, prompt: str, schema: dict, system: str | None = None) -> dict:

        return self.provider.generate_json(prompt, schema=schema, system=system)
