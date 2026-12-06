type Props = {
  replies: string[];
  onPick: (text: string) => void;
  busy: boolean;
};

// One-click replies. Each is sent as the customer's own message.
const Suggestions = ({ replies, onPick, busy }: Props) => (
  <div className="suggestions">
    {replies.map((reply) => (
      <button
        key={reply}
        type="button"
        className="chip"
        onClick={() => onPick(reply)}
        disabled={busy}
      >
        {reply}
      </button>
    ))}
  </div>
);

export default Suggestions;
