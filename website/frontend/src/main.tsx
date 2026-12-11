import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './style.css';

type BoundaryState = { failed: boolean; errorMessage: string };
class AppErrorBoundary extends React.Component<React.PropsWithChildren, BoundaryState> {
  state: BoundaryState = { failed: false, errorMessage: '' };
  static getDerivedStateFromError(error: unknown): BoundaryState {
    const message = error instanceof Error ? error.stack || error.message : String(error);
    return { failed: true, errorMessage: message };
  }
  componentDidCatch(error: Error) {
    console.error("Nova4: erreur inattendue de l'interface", error);
  }
  render() {
    if (this.state.failed)
      return (
        <main className="app-crash">
          <div>
            <h1>Nova4 a rencontré un problème d'affichage</h1>
            <p>
              Le détail ci-dessous permet d'identifier précisément le bug. La conversation reste
              conservée.
            </p>
            <pre
              style={{
                whiteSpace: 'pre-wrap',
                overflowWrap: 'anywhere',
                textAlign: 'left',
                maxHeight: '45vh',
                overflow: 'auto',
                padding: 12,
                background: '#11111b',
                borderRadius: 8,
                color: '#ffd9ad',
                fontSize: 12,
              }}
            >
              {this.state.errorMessage}
            </pre>
            <button onClick={() => window.location.reload()}>Recharger Nova4</button>
          </div>
        </main>
      );
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>
);
