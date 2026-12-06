import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import Overview from './pages/Overview';

// Reveal Material Symbols only once the font is actually available (see index.css).
document.fonts
  .load('24px "Material Symbols Outlined"', 'dashboard')
  .then((faces) => {
    if (faces.length) document.documentElement.classList.add('icons-ready');
  })
  .catch(() => {});

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Overview />
  </StrictMode>,
);
