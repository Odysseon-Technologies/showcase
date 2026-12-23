import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';

import App from './App';
import { savedTheme } from './hooks/useTheme';

// Fonts come from our own server, so no other company learns who opens the app.
import '@fontsource-variable/manrope/wght.css';
import '@fontsource-variable/space-grotesk/wght.css';
import '@fontsource/space-mono/latin-400.css';
import '@fontsource/space-mono/latin-700.css';

import './styles/tokens.css';
import './styles/app.css';

document.documentElement.dataset.theme = savedTheme();

const container = document.getElementById('root');

if (!container) {
  throw new Error('ATLAS failed to start: missing #root element in index.html.');
}

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
