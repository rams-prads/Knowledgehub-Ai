from google import genai

from app.core.config import settings


class GeminiProvider:

    def __init__(self):

        self.client = genai.Client(
            api_key=settings.GEMINI_API_KEY
        )

    def generate(
        self,
        prompt: str,
    ) -> str:

        response = self.client.models.generate_content(
            model="gemini-3.6-flash",
            contents=prompt,
        )

        return response.text

    def generate_stream(
        self,
        prompt: str,
    ):

        for chunk in self.client.models.generate_content_stream(
            model="gemini-3.6-flash",
            contents=prompt,
        ):

            if chunk.text:
                yield chunk.text