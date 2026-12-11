import { useState } from "react";

const SUGGESTIONS = [
  "Which SKUs are low or out of stock?",
  "Which orders are pending?",
  "Which brand has the highest stock value?",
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
        { id: `assistant-${Date.now()}`, role: "assistant", text: answer.reply },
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
        <div><h2>ERP AI assistant</h2><p>Ask live questions about stock, orders, and operations.</p></div>
        <span>Live ERP context</span>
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
          </article>
        ))}
      </div>
      <form className="assistant-user-form" onSubmit={submit}>
        <input value={input} maxLength="2000" placeholder="Ask about stock or orders"
          onChange={(event) => setInput(event.target.value)} />
        <button type="submit" disabled={sending || !input.trim()}>{sending ? "Thinking…" : "Ask"}</button>
      </form>
    </section>
  );
}
