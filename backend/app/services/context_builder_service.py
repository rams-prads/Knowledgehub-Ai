from app.core.config import settings


class ContextBuilderService:

    MAX_OVERLAP_PROBE = 300

    def build_context(
        self,
        chunks,
        max_characters: int | None = None,
    ) -> str:

        if max_characters is None:
            max_characters = settings.CONTEXT_MAX_CHARS

        # Accept retrieval Hits or (chunk, distance) pairs.
        plain = [getattr(item, "chunk", None) or item[0] for item in chunks]
        plain = self._most_relevant(plain, max_characters)

        # Sort into document order and group contiguous chunks so the
        # model reads coherent passages instead of shuffled fragments.
        ordered = sorted(
            plain,
            key=lambda chunk: (chunk.document_id, chunk.chunk_index),
        )

        runs = self._group_runs(ordered)

        context = ""
        current_length = 0

        for run in runs:

            block = self._render_run(run)

            if current_length + len(block) > max_characters:
                continue

            context += block
            current_length += len(block)

        return context.rstrip()

    # Room for one block's [Document | Section | Page] line.
    HEADER_CHARS = 170

    def _most_relevant(self, plain, max_characters: int) -> list:
        """The chunks that fit, taken in the order given (best first), so
        what is dropped is the least relevant and not whatever comes last
        in the document."""

        kept = []
        used = 0

        for chunk in plain:

            size = len(chunk.text) + self.HEADER_CHARS

            if used + size > max_characters and kept:
                continue

            kept.append(chunk)
            used += size

        return kept

    def _group_runs(self, ordered):

        runs = []
        current = []

        for chunk in ordered:

            # A run must stay within one section: the block header
            # carries a single section title and page range, so merging
            # across a section boundary would misattribute both.
            if (
                current
                and chunk.document_id == current[-1].document_id
                and chunk.chunk_index - current[-1].chunk_index <= 1
                and chunk.section_title == current[-1].section_title
            ):
                if chunk.chunk_index == current[-1].chunk_index:
                    continue

                current.append(chunk)

            else:
                if current:
                    runs.append(current)

                current = [chunk]

        if current:
            runs.append(current)

        return runs

    def _render_run(self, run) -> str:

        first = run[0]

        document_name = (
            first.document.original_filename
            if first.document
            else first.document_id
        )

        section_title = next(
            (
                chunk.section_title
                for chunk in run
                if chunk.section_title
            ),
            None,
        )

        page_starts = [
            chunk.page_start for chunk in run
            if chunk.page_start is not None
        ]
        page_ends = [
            chunk.page_end for chunk in run
            if chunk.page_end is not None
        ]

        header = f"[Document: {document_name}"

        if section_title:
            header += f" | Section: {section_title}"

        if page_starts and page_ends:

            first_page = min(page_starts)
            last_page = max(page_ends)

            header += (
                f" | Page: {first_page}"
                if first_page == last_page
                else f" | Pages: {first_page}-{last_page}"
            )

        header += "]"

        body = ""

        for chunk in run:
            body = self._append_with_overlap_dedup(body, chunk.text.strip())

        return f"{header}\n{body}\n\n"

    def _append_with_overlap_dedup(self, buffer: str, text: str) -> str:
        """Append text, skipping the longest buffer suffix that the new
        text starts with (removes the sliding-window overlap)."""

        if not buffer:
            return text

        probe = min(len(buffer), len(text), self.MAX_OVERLAP_PROBE)

        for size in range(probe, 0, -1):

            if buffer.endswith(text[:size]):
                return buffer + text[size:]

        return buffer + "\n" + text
