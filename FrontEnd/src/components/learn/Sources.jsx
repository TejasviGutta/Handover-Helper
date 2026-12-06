import { Link } from "react-router-dom";

export default function Sources({ sources = [] }) {
  const receipt = sources.find(source => source.gap_recorded);
  if (receipt) return <p>Question added to <Link to={`/close-gaps?handover=${encodeURIComponent(receipt.handover_id)}`}>Close the gaps</Link>.</p>;
  if (sources.some(source => source.gap_claim)) return <p>Gap recording has not been confirmed.</p>;
  if (!sources.length) return null;
  return (
    <div className="learn-sources">
      <strong>Sources</strong>
      <ul>{sources.map((source, index) => (
        <li key={`${source.filename}-${source.location}-${index}`}>
          {source.filename} <span>{source.location}</span>
        </li>
      ))}</ul>
    </div>
  );
}
