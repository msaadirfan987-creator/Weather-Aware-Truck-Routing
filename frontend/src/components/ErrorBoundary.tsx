import { Component, type ReactNode } from 'react';

/** Without this, one error while drawing would leave a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { problem: string | null }> {
  state = { problem: null };

  static getDerivedStateFromError(error: unknown) {
    return { problem: error instanceof Error ? error.message : String(error) };
  }

  render() {
    if (this.state.problem === null) return this.props.children;
    return (
      <div className="crash" role="alert">
        <h1>Clear Haul stopped working</h1>
        <p>Please load the page again. If this keeps happening, try a current version of Chrome, Edge or Firefox.</p>
        <p className="hint">Details: {this.state.problem}</p>
        <button type="button" className="primary" onClick={() => location.reload()}>
          Load again
        </button>
      </div>
    );
  }
}
