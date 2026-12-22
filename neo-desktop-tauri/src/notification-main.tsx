import React from 'react';
import ReactDOM from 'react-dom/client';
import NotificationWindow from './components/NotificationWindow';
import { ThemeProvider } from './themes/ThemeProvider';
import './styles/themes.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ThemeProvider surface="overlay">
      <NotificationWindow />
    </ThemeProvider>
  </React.StrictMode>,
);
