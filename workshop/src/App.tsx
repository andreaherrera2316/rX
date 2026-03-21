import { useState, useEffect, useCallback } from "react";
import { BrowserRouter, Routes, Route, Link } from "react-router-dom";
import { Header } from "./components/Header";
import { ChatSection } from "./components/ChatSection";
import { EnrollSection } from "./components/EnrollSection";
import { ChallengeSection } from "./components/ChallengeSection";
import { getProfiles, type Profile } from "./lib/api";
import { Docs } from "./pages/Docs";

function Home() {
  const [profiles, setProfiles] = useState<Profile[]>([]);

  const refresh = useCallback(async () => {
    try {
      setProfiles(await getProfiles());
    } catch { /* offline */ }
  }, []);

  useEffect(() => { refresh(); const id = setInterval(refresh, 5000); return () => clearInterval(id); }, [refresh]);

  return (
    <div className="min-h-dvh bg-black text-white">
      <Header profiles={profiles} />

      <div className="max-w-md mx-auto px-4 space-y-6 pb-12">
        <ChatSection />
        <EnrollSection onEnrolled={refresh} />
        <ChallengeSection />

        <div className="text-center pt-4">
          <Link to="/docs" className="text-blue-400 underline text-sm">
            Documentación API →
          </Link>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/docs" element={<Docs />} />
      </Routes>
    </BrowserRouter>
  );
}
