import { ArrowUp, ChevronDown, FileText, Library, Loader2, MessageSquareText, Scale, Square } from "lucide-react";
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
  const current = scopeOptions.find((option) => option.value === scope);
  const oneDocument = Boolean(scope?.startsWith("doc:"));

  return (
    <footer className="composer-wrap">
      <div
        className={`composer ${mode === "dispute" ? "is-dispute" : ""}`}
        onClick={(event) => {
          // A click on the card's padding still lands in the text box.
          if (event.target === event.currentTarget) fieldRef.current?.focus();
        }}
      >
        <label className="sr-only" htmlFor="kh-question">
          Your question
        </label>
        <textarea
          disabled={disabled}
          id="kh-question"
          placeholder={
            mode === "dispute"
              ? "Describe the dispute: who claims what, and under which rule"
              : "Ask about the rules and regulations"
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
          <div aria-label="Answer style" className="mode-pick" role="radiogroup">
            <button
              aria-checked={mode === "answer"}
              aria-label="Answer"
              role="radio"
              title="A direct answer with the operative provision quoted"
              type="button"
              onClick={() => onModeChange("answer")}
            >
              <MessageSquareText aria-hidden="true" size={14} />
              <span>Answer</span>
            </button>
            <button
              aria-checked={mode === "dispute"}
              aria-label="Dispute analysis"
              role="radio"
              title="Reads more of the documents and sets out every relevant provision, any conflicts, and each side's position"
              type="button"
              onClick={() => onModeChange("dispute")}
            >
              <Scale aria-hidden="true" size={14} />
              <span>Dispute analysis</span>
            </button>
          </div>

          {onScopeChange && scopeOptions.length > 0 ? (
            <label className={`scope-pick ${oneDocument ? "is-narrowed" : ""}`} title="Which documents the next question searches">
              {oneDocument ? <FileText aria-hidden="true" size={14} /> : <Library aria-hidden="true" size={14} />}
              <span aria-hidden="true" className="scope-pick-text">
                {current?.label ?? "All documents"}
              </span>
              <ChevronDown aria-hidden="true" className="scope-pick-chevron" size={13} />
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

          {isSending && onStop ? (
            <button aria-label="Stop answering" className="send-btn is-stop" title="Stop" type="button" onClick={onStop}>
              <Square fill="currentColor" size={11} />
            </button>
          ) : (
            <button
              aria-label="Send message"
              className="send-btn"
              disabled={disabled || isSending || value.trim().length === 0}
              title="Send (Enter)"
              type="button"
              onClick={submitMessage}
            >
              {isSending ? <Loader2 className="spin" size={16} /> : <ArrowUp size={17} strokeWidth={2.3} />}
            </button>
          )}
        </div>
      </div>
      <p className="composer-note">
        Answers can contain mistakes. Check the quoted provision before you rely on it.
      </p>
    </footer>
  );
}
