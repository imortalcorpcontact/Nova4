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
  res.setHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
}

export default async function handler(req, res) {
  applyCors(req, res);
  if (req.method === "OPTIONS") return res.status(204).end();
  if (req.method !== "GET") {
    res.setHeader("Allow", "GET, OPTIONS");
    return res.status(405).json({ detail: "Méthode non autorisée." });
  }

  const baseUrl = process.env.NOVA5_API_URL?.replace(/\/+$/, "");
  if (!baseUrl) {
    return res.status(503).json({ status: "offline", model_loaded: false });
  }

  try {
    const upstream = await fetch(baseUrl + "/health", {
      signal: AbortSignal.timeout(8000),
    });
    const data = await upstream.json().catch(() => ({}));
    if (!upstream.ok) {
      return res.status(503).json({ status: "offline", model_loaded: false });
    }
    return res.status(200).json({
      status: data.status || "online",
      model: "Nova5",
      device: data.device || "cpu",
      model_loaded: Boolean(data.model_loaded),
    });
  } catch {
    return res.status(503).json({ status: "offline", model_loaded: false });
  }
}
