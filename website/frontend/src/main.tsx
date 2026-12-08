import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./style.css";

class AppErrorBoundary extends React.Component<React.PropsWithChildren, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error) { console.error("Nova4: erreur inattendue de l'interface", error); }
  render() {
    if (this.state.failed) return <main className="app-crash"><div><h1>Nova4 a rencontré un problème d'affichage</h1><p>La conversation est conservée. Recharge la page pour réessayer.</p><button onClick={() => window.location.reload()}>Recharger Nova4</button></div></main>;
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><AppErrorBoundary><App /></AppErrorBoundary></React.StrictMode>
);
