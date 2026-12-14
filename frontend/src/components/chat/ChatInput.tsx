import { Loader2, MessageSquareText, Scale, SendHorizontal, Square } from "lucide-react";
import { useState } from "react";

import type { ChatMode } from "../../types/api";

interface ChatInputProps {
  disabled?: boolean;
  isSending: boolean;
  mode: ChatMode;
  onModeChange: (mode: ChatMode) => void;
  onSubmit: (message: string) => void;
  onStop?: () => void;
}

export default function ChatInput({
  disabled = false,
  isSending,
  mode,
  onModeChange,
  onSubmit,
  onStop,
}: ChatInputProps) {
  const [value, setValue] = useState("");

  function submitMessage() {
    const message = value.trim();
    if (!message || disabled || isSending) {
      return;
    }

    onSubmit(message);
    setValue("");
  }

  return (
    <footer className="chat-composer-wrap">
      <div className="mode-toggle" role="radiogroup" aria-label="Answer style">
        <button
          aria-checked={mode === "answer"}
          className={mode === "answer" ? "is-selected" : ""}
          role="radio"
          title="A direct answer with the operative provision quoted"
          type="button"
          onClick={() => onModeChange("answer")}
        >
          <MessageSquareText size={14} />
          Answer
        </button>
        <button
          aria-checked={mode === "dispute"}
          className={mode === "dispute" ? "is-selected" : ""}
          role="radio"
          title="Reads more of the documents and sets out every relevant provision, conflicts, and each side's position"
          type="button"
          onClick={() => onModeChange("dispute")}
        >
          <Scale size={14} />
          Dispute analysis
        </button>
      </div>

      <div className="chat-composer">
        <textarea
          disabled={disabled}
          placeholder={
            mode === "dispute"
              ? "Describe the dispute: who claims what, and under which rule..."
              : "Ask about your documents..."
          }
          rows={mode === "dispute" ? 3 : 1}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              submitMessage();
            }
          }}
        />

        {isSending && onStop ? (
          <button aria-label="Stop answering" title="Stop" type="button" onClick={onStop}>
            <Square size={16} />
          </button>
        ) : (
          <button
            aria-label="Send message"
            disabled={disabled || isSending || value.trim().length === 0}
            type="button"
            onClick={submitMessage}
          >
            {isSending ? <Loader2 className="spin" size={18} /> : <SendHorizontal size={18} />}
          </button>
        )}
      </div>
      <p>Answers come only from the indexed documents. Click a source to check it.</p>
    </footer>
  );
}
