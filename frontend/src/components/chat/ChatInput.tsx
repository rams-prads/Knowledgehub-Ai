import { ArrowUp, BookOpen, Loader2, MessageSquareText, Scale, Square } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";

import type { ChatMode } from "../../types/api";

export interface ScopeOption {
  value: string;
  label: string;
  group?: string;
}

interface ChatInputProps {
  disabled?: boolean;
  isSending: boolean;
  mode: ChatMode;
  onModeChange: (mode: ChatMode) => void;
  onSubmit: (message: string) => void;
  onStop?: () => void;
  /** What the next question searches. Hidden when no handler is given. */
  scope?: string;
  scopeOptions?: ScopeOption[];
  onScopeChange?: (value: string) => void;
}

const MAX_HEIGHT = 220;

export default function ChatInput({
  disabled = false,
  isSending,
  mode,
  onModeChange,
  onSubmit,
  onStop,
  scope,
  scopeOptions = [],
  onScopeChange,
}: ChatInputProps) {
  const [value, setValue] = useState("");
  const fieldRef = useRef<HTMLTextAreaElement | null>(null);

  // Grow with the question, up to a limit, then scroll.
  useLayoutEffect(() => {
    const field = fieldRef.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${Math.min(field.scrollHeight, MAX_HEIGHT)}px`;
  }, [value, mode]);

  function submitMessage() {
    const message = value.trim();
    if (!message || disabled || isSending) {
      return;
    }

    onSubmit(message);
    setValue("");
  }

  const grouped = scopeOptions.filter((option) => option.group);
  const groupName = grouped[0]?.group;

  return (
    <footer className="composer-wrap">
      <div className={`composer ${mode === "dispute" ? "is-dispute" : ""}`}>
        <label className="sr-only" htmlFor="kh-question">
          Your question
        </label>
        <textarea
          disabled={disabled}
          id="kh-question"
          placeholder={
            mode === "dispute"
              ? "Describe the dispute: who claims what, and under which rule"
              : "Ask about the rules, for example who can grant leave of absence"
          }
          ref={fieldRef}
          rows={mode === "dispute" ? 3 : 1}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              submitMessage();
            }
          }}
        />

        <div className="composer-bar">
          <div aria-label="Answer style" className="segmented" role="radiogroup">
            <button
              aria-checked={mode === "answer"}
              role="radio"
              title="A direct answer with the operative provision quoted"
              type="button"
              onClick={() => onModeChange("answer")}
            >
              <MessageSquareText aria-hidden="true" size={14} />
              Answer
            </button>
            <button
              aria-checked={mode === "dispute"}
              role="radio"
              title="Reads more of the documents and sets out every relevant provision, any conflicts, and each side's position"
              type="button"
              onClick={() => onModeChange("dispute")}
            >
              <Scale aria-hidden="true" size={14} />
              Dispute analysis
            </button>
          </div>

          {onScopeChange && scopeOptions.length > 0 ? (
            <label className="scope-pick" title="Which documents the next question searches">
              <BookOpen aria-hidden="true" size={14} />
              <span className="sr-only">Search in</span>
              <select value={scope} onChange={(event) => onScopeChange(event.target.value)}>
                {scopeOptions
                  .filter((option) => !option.group)
                  .map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                {grouped.length > 0 ? (
                  <optgroup label={groupName}>
                    {grouped.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
              </select>
            </label>
          ) : null}

          <span className="composer-hint" aria-hidden="true">
            Shift + Enter for a new line
          </span>

          {isSending && onStop ? (
            <button aria-label="Stop answering" className="send-btn is-stop" title="Stop" type="button" onClick={onStop}>
              <Square fill="currentColor" size={12} />
            </button>
          ) : (
            <button
              aria-label="Send message"
              className="send-btn"
              disabled={disabled || isSending || value.trim().length === 0}
              title="Send"
              type="button"
              onClick={submitMessage}
            >
              {isSending ? <Loader2 className="spin" size={17} /> : <ArrowUp size={17} strokeWidth={2.4} />}
            </button>
          )}
        </div>
      </div>
    </footer>
  );
}
