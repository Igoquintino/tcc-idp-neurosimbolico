import { FileSpreadsheet, SlidersHorizontal } from 'lucide-react';
import { BrowserRouter, NavLink, Outlet, Route, Routes } from 'react-router-dom';

import ProcessPage from './pages/ProcessPage.jsx';
import ProfilesPage from './pages/ProfilesPage.jsx';
import ReviewPage from './pages/ReviewPage.jsx';

export function AppLayout() {
  return (
    <div className="app-layout">
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink className="topbar-brand" to="/">
            <FileSpreadsheet size={20} aria-hidden="true" />
            <span>IDP Neuro-Simbólico · UFOPA</span>
          </NavLink>
          <nav className="topbar-nav" aria-label="Navegação principal">
            <NavLink
              to="/"
              end
              className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
            >
              Processar
            </NavLink>
            <NavLink
              to="/perfis"
              className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
            >
              <SlidersHorizontal size={16} aria-hidden="true" />
              Perfis
            </NavLink>
          </nav>
        </div>
      </header>
      <main className="main-container">
        <Outlet />
      </main>
    </div>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/" element={<ProcessPage />} />
        <Route path="/documentos/:jobId" element={<ReviewPage />} />
        <Route path="/perfis" element={<ProfilesPage />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}
