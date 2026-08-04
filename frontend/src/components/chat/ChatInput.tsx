import { Loader2, SendHorizontal } from "lucide-react";
import { useState } from "react";

interface ChatInputProps {
  disabled?: boolean;
  isSending: boolean;
  onSubmit: (message: string) => void;
}

export default function ChatInput({ disabled = false, isSending, onSubmit }: ChatInputProps) {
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
      <div className="chat-composer">
        <textarea
          disabled={disabled || isSending}
          placeholder="Ask about your documents..."
          rows={1}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              submitMessage();
            }
          }}
        />

        <button
          aria-label="Send message"
          disabled={disabled || isSending || value.trim().length === 0}
          type="button"
          onClick={submitMessage}
        >
          {isSending ? <Loader2 className="spin" size={18} /> : <SendHorizontal size={18} />}
        </button>
      </div>
      <p>Answers are generated only from retrieved document context.</p>
    </footer>
  );
}
