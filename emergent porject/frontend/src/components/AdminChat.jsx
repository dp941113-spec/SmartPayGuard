import { useEffect, useRef, useState } from "react";
import { Bot, MessageCircle, Send, UserRound, X } from "lucide-react";
import { api, getErrorDetail } from "@/lib/api";

export function AdminChat({ onUnauthorized }) {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const endOfMessages = useRef(null);

  useEffect(() => {
    if (typeof endOfMessages.current?.scrollIntoView === "function") {
      endOfMessages.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, open]);

  const sendMessage = async (event) => {
    event.preventDefault();
    const content = draft.trim();
    if (!content || sending) return;

    const conversation = [
      ...messages.slice(-9),
      { role: "user", content },
    ];
    setMessages(conversation);
    setDraft("");
    setError("");
    setSending(true);

    try {
      const response = await api.aiChat(conversation);
      setMessages((current) => [
        ...current,
        { role: "assistant", content: response.data.reply },
      ].slice(-10));
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, "The AI assistant could not answer. Please try again."));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="admin-chat" data-testid="admin-chat">
      {open && (
        <section className="admin-chat-panel" aria-label="Admin AI assistant">
          <header className="admin-chat-header">
            <div>
              <span className="section-kicker">SMARTPAY GUARD</span>
              <h3>Admin AI assistant</h3>
            </div>
            <button
              type="button"
              className="icon-btn"
              aria-label="Close AI assistant"
              data-testid="admin-chat-close"
              onClick={() => setOpen(false)}
            >
              <X size={18} />
            </button>
          </header>
          <div className="admin-chat-messages" data-testid="admin-chat-messages" aria-live="polite">
            {messages.length === 0 && (
              <div className="admin-chat-welcome">
                Ask about fraud signals, transaction reviews, or response steps.
                Don&apos;t include passwords, OTPs, or sensitive account data.
              </div>
            )}
            {messages.map((message, index) => (
              <div className={`admin-chat-message ${message.role}`} key={`${index}-${message.role}`}>
                {message.role === "assistant" ? <Bot size={15} /> : <UserRound size={15} />}
                <p>{message.content}</p>
              </div>
            ))}
            {sending && <div className="admin-chat-status">Thinking…</div>}
            {error && <div className="admin-chat-error" role="alert">{error}</div>}
            <div ref={endOfMessages} />
          </div>
          <form className="admin-chat-form" onSubmit={sendMessage}>
            <textarea
              data-testid="admin-chat-input"
              aria-label="Ask the AI assistant"
              placeholder="Ask a question…"
              maxLength={2000}
              rows={2}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
            <button
              type="submit"
              aria-label="Send message"
              data-testid="admin-chat-send"
              disabled={sending || !draft.trim()}
            >
              <Send size={16} />
            </button>
          </form>
        </section>
      )}
      <button
        type="button"
        className="admin-chat-launcher"
        aria-label={open ? "Hide AI assistant" : "Open AI assistant"}
        aria-expanded={open}
        data-testid="admin-chat-launcher"
        onClick={() => setOpen((current) => !current)}
      >
        {open ? <X size={19} /> : <MessageCircle size={19} />}
        <span>{open ? "Close" : "Ask AI"}</span>
      </button>
    </div>
  );
}
