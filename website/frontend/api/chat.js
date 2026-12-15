function applyCors(req, res) {
  const allowed = (process.env.ALLOWED_ORIGINS || "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  const origin = req.headers.origin;
  if (origin && allowed.includes(origin)) {
    res.setHeader("Access-Control-Allow-Origin", origin);
    res.setHeader("Vary", "Origin");
  }
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
}

export default async function handler(req, res) {
  applyCors(req, res);
  if (req.method === "OPTIONS") return res.status(204).end();
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST, OPTIONS");
    return res.status(405).json({ detail: "Méthode non autorisée." });
  }

  const baseUrl = process.env.NOVA5_API_URL?.replace(/\/+$/, "");
  const apiKey = process.env.NOVA5_API_KEY;
  if (!baseUrl || !apiKey) {
    return res.status(503).json({ detail: "Le relais Nova5 n'est pas encore configuré." });
  }

  const body = req.body;
  if (!body || !Array.isArray(body.messages) || body.messages.length === 0) {
    return res.status(400).json({ detail: "La conversation est vide ou invalide." });
  }

  const messages = body.messages
    .filter((item) =>
      item &&
      (item.role === "user" || item.role === "assistant") &&
      typeof item.content === "string"
    )
    .slice(-8)
    .map((item) => ({
      role: item.role,
      content: item.content.trim().slice(0, 1200),
    }))
    .filter((item) => item.content.length > 0);

  if (!messages.length) {
    return res.status(400).json({ detail: "Aucun message exploitable." });
  }

  const instructions = typeof body.instructions === "string"
    ? body.instructions.trim().slice(0, 1000)
    : "";
  const history = messages
    .map((item) => (item.role === "user" ? "Utilisateur : " : "Nova : ") + item.content)
    .join("\n");
  const prompt = [
    "Tu es Nova, un assistant IA francophone. Réponds clairement et honnêtement.",
    instructions ? "Consignes de l'utilisateur : " + instructions : "",
    "Conversation :",
    history,
    "Nova :",
  ].filter(Boolean).join("\n\n").slice(-5000);

  const requestedTokens = Number(body.max_new_tokens);
  const maxNewTokens = Number.isFinite(requestedTokens)
    ? Math.max(1, Math.min(100, Math.floor(requestedTokens)))
    : 40;
  const requestedTemperature = Number(body.temperature);
  const temperature = Number.isFinite(requestedTemperature)
    ? Math.max(0.1, Math.min(2, requestedTemperature))
    : 0.8;

  try {
    const upstream = await fetch(baseUrl + "/generate", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": apiKey,
      },
      body: JSON.stringify({
        prompt,
        max_new_tokens: maxNewTokens,
        temperature,
      }),
      signal: AbortSignal.timeout(55000),
    });
    const data = await upstream.json().catch(() => ({}));
    if (!upstream.ok) {
      return res.status(upstream.status).json({
        detail: data.detail || "Le moteur Nova5 a refusé la requête.",
      });
    }
    return res.status(200).json({
      reply: typeof data.response === "string" ? data.response : "",
      model: "Nova5",
      provider: "Imortal Corp",
      tokens_generated: data.tokens_generated ?? null,
    });
  } catch (error) {
    const timedOut = error?.name === "TimeoutError" || error?.name === "AbortError";
    return res.status(timedOut ? 504 : 502).json({
      detail: timedOut
        ? "Nova5 met trop de temps à répondre. Réessaie dans un instant."
        : "Impossible de joindre le moteur Nova5. Vérifie que Lightning et le tunnel sont actifs.",
    });
  }
}
