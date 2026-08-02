from app.services.context_builder_service import ContextBuilderService
context_builder = ContextBuilderService()
context = context_builder.build_context(chunks)

print(context)

print("=" * 100)

prompt = context_builder.build_prompt(
    question="What ML projects are mentioned?",
    context=context,
)

print(prompt)