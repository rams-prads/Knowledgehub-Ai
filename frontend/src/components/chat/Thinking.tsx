/** The stage the server reports, with a soft moving shine on the text. */
export default function Thinking({ text }: { text: string }) {
  return (
    <div className="thinking" role="status">
      <span aria-hidden="true" className="thinking-mark">
        <span />
        <span />
        <span />
      </span>
      <span className="shimmer">{text}</span>
    </div>
  );
}
