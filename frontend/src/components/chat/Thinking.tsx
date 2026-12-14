import IpuLoader from "../common/IpuLoader";

/** The stage the server reports, beside the little 3D IPU, with a soft moving shine on the text. */
export default function Thinking({ text }: { text: string }) {
  return (
    <div className="thinking" role="status">
      <IpuLoader size="sm" />
      <span className="shimmer">{text}</span>
    </div>
  );
}
