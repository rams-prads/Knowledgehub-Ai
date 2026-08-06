import { ArrowRight, FileText, MessageSquareText, Quote } from "lucide-react";
import type { ReactNode } from "react";

interface LandingPageProps {
  onStart: () => void;
  backendStatus: "checking" | "healthy" | "offline";
}

export default function LandingPage({ onStart, backendStatus }: LandingPageProps) {
  return (
    <div className="kh-landing">
      <div className="kh-landing-inner">
        <img
          className="kh-landing-emblem"
          src="/ipu-logo.png"
          alt="Guru Gobind Singh Indraprastha University"
        />

        <h1 className="kh-landing-title">KnowledgeHub AI</h1>

        <p className="kh-landing-subtitle">
          Ask questions about your documents and get answers grounded in the
          source text — every claim traced back to its section and page.
        </p>

        <button className="kh-landing-cta" type="button" onClick={onStart}>
          Get started
          <ArrowRight size={17} />
        </button>

        <div className="kh-landing-features">
          <Feature
            icon={<FileText size={18} />}
            title="Upload PDFs"
            text="Documents are parsed and indexed in the background, section by section."
          />
          <Feature
            icon={<MessageSquareText size={18} />}
            title="Grounded answers"
            text="Responses are built only from the passages retrieved from your documents."
          />
          <Feature
            icon={<Quote size={18} />}
            title="Real citations"
            text="Every source shows the section it came from and the page it sits on."
          />
        </div>

        <div className="kh-landing-status">
          <span>Backend</span>
          <strong className={`kh-status kh-status-${backendStatus}`}>
            {backendStatus}
          </strong>
        </div>
      </div>
    </div>
  );
}

interface FeatureProps {
  icon: ReactNode;
  title: string;
  text: string;
}

function Feature({ icon, title, text }: FeatureProps) {
  return (
    <div className="kh-landing-feature">
      <div className="kh-landing-feature-icon">{icon}</div>
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  );
}
