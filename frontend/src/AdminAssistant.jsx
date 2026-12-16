import { useState } from "react";

const SUGGESTIONS = [
  "What needs attention today?",
  "Which SKUs are low or out of stock?",
  "Which brand has the highest stock value?",
  "Show pending orders and open enquiries.",
  "Which brand had the highest sales in the last 15 days?",
  "Which customers had the most sales in the last 15 days?",
];

export default function AdminAssistant({ api }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const ask = async (text) => {
    const question = text.trim();
    if (!question) return;
    setSending(true);
    setError("");
    try {
      const answer = await api("/admin/assistant/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: question }),
      });
      setMessages((current) => [
        ...current,
        { id: `user-${Date.now()}`, role: "user", text: question },
        {
          id: `assistant-${Date.now()}`,
          role: "assistant",
          text: answer.reply,
          evidence: answer.evidence || [],
        },
      ]);
      setInput("");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSending(false);
    }
  };

  const submit = (event) => {
    event.preventDefault();
    ask(input);
  };

  return (
    <section className="admin-assistant">
      <div className="admin-assistant-heading">
        <div>
          <h2>ERP AI assistant</h2>
          <p>Ask about live stock, orders, enquiries, and recent sales.</p>
        </div>
        <span>Live ERP tools · read-only</span>
      </div>
      {error && <p className="assistant-error" role="alert">{error}</p>}
      <div className="admin-assistant-suggestions">
        {SUGGESTIONS.map((suggestion) => (
          <button type="button" className="stock-secondary" key={suggestion}
            disabled={sending} onClick={() => ask(suggestion)}>{suggestion}</button>
        ))}
      </div>
      <div className="admin-assistant-messages" aria-live="polite">
        {messages.length === 0 && <p>Ask a question to get a live ERP answer.</p>}
        {messages.map((message) => (
          <article className={`assistant-message ${message.role}`} key={message.id}>
            <strong>{message.role === "user" ? "You" : "Assistant"}</strong>
            <p>{message.text}</p>
            {message.role === "assistant" && message.evidence?.length > 0 && (
              <details className="assistant-evidence">
                <summary>Supporting data ({message.evidence.length} tool{message.evidence.length === 1 ? "" : "s"})</summary>
                <div className="assistant-evidence-list">
                  {message.evidence.map((entry, index) => (
                    <section className="assistant-evidence-item" key={`${entry.tool}-${index}`}>
                      <strong>{entry.tool.replaceAll("_", " ")}</strong>
                      <pre>{JSON.stringify(entry.result, null, 2)}</pre>
                    </section>
                  ))}
                </div>
              </details>
            )}
          </article>
        ))}
      </div>
      <form className="assistant-user-form" onSubmit={submit}>
        <input value={input} maxLength="2000" placeholder="Ask about stock, orders, enquiries, sales, or customers"
          onChange={(event) => setInput(event.target.value)} />
        <button type="submit" disabled={sending || !input.trim()}>{sending ? "Thinking…" : "Ask"}</button>
      </form>
    </section>
  );
}
