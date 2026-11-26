import { initializeApp, getApps } from "https://www.gstatic.com/firebasejs/11.6.1/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup,
  signOut as firebaseSignOut,
} from "https://www.gstatic.com/firebasejs/11.6.1/firebase-auth.js";

export const SCOPES = [
  "https://www.googleapis.com/auth/drive.readonly",
];

let firebaseApp = null;
let authInstance = null;
let provider = null;
let isSigningIn = false;
// Keep OAuth access token strictly in memory (never localStorage/sessionStorage)
let cachedAccessToken = null;
let currentUser = null;
let initPromise = null;
const listeners = new Set();

function notifyListeners() {
  const snapshot = {
    ready: Boolean(authInstance),
    signedIn: Boolean(currentUser && cachedAccessToken),
    hasUserWithoutToken: Boolean(currentUser && !cachedAccessToken),
    user: currentUser
      ? {
          uid: currentUser.uid,
          email: currentUser.email || "",
          displayName: currentUser.displayName || "",
          photoURL: currentUser.photoURL || "",
        }
      : null,
  };
  for (const fn of listeners) {
    try {
      fn(snapshot);
    } catch {
      // ignore listener errors
    }
  }
}

async function ensureInitialized() {
  if (authInstance) return true;
  if (initPromise) return initPromise;

  initPromise = (async () => {
    try {
      const res = await fetch("/api/firebase-config");
      if (!res.ok) return false;
      const cfg = await res.json();
      if (!cfg?.apiKey || !cfg?.projectId || !cfg?.authDomain) {
        return false;
      }

      firebaseApp = getApps().length ? getApps()[0] : initializeApp(cfg);
      authInstance = getAuth(firebaseApp);
      provider = new GoogleAuthProvider();
      for (const scope of SCOPES) {
        provider.addScope(scope);
      }

      onAuthStateChanged(authInstance, (user) => {
        currentUser = user;
        if (user) {
          if (!cachedAccessToken && !isSigningIn) {
            cachedAccessToken = null;
          }
        } else {
          cachedAccessToken = null;
        }
        notifyListeners();
      });

      notifyListeners();
      return true;
    } catch (err) {
      console.warn("[GoogleDriveAuth] Initialization failed:", err);
      return false;
    }
  })();

  return initPromise;
}

async function signIn() {
  const ready = await ensureInitialized();
  if (!ready || !authInstance || !provider) {
    throw new Error("Google Drive 連線設定尚未就緒，請重新整理後再試。");
  }
  try {
    isSigningIn = true;
    const result = await signInWithPopup(authInstance, provider);
    const credential = GoogleAuthProvider.credentialFromResult(result);
    if (!credential?.accessToken) {
      throw new Error("未能取得 Google Drive 存取權杖，請再試一次。");
    }
    cachedAccessToken = credential.accessToken;
    currentUser = result.user;
    notifyListeners();
    return {
      user: {
        uid: result.user.uid,
        email: result.user.email || "",
        displayName: result.user.displayName || "",
        photoURL: result.user.photoURL || "",
      },
      accessToken: cachedAccessToken,
    };
  } finally {
    isSigningIn = false;
  }
}

async function logout() {
  cachedAccessToken = null;
  currentUser = null;
  if (authInstance) {
    try {
      await firebaseSignOut(authInstance);
    } catch {
      // ignore
    }
  }
  notifyListeners();
}

function getAccessToken() {
  return cachedAccessToken;
}

function clearToken() {
  cachedAccessToken = null;
  notifyListeners();
}

function subscribe(fn) {
  listeners.add(fn);
  notifyListeners();
  return () => listeners.delete(fn);
}

window.GoogleDriveAuth = {
  SCOPES,
  init: ensureInitialized,
  signIn,
  logout,
  getAccessToken,
  clearToken,
  subscribe,
  getState: () => ({
    ready: Boolean(authInstance),
    signedIn: Boolean(currentUser && cachedAccessToken),
    user: currentUser
      ? {
          uid: currentUser.uid,
          email: currentUser.email || "",
          displayName: currentUser.displayName || "",
          photoURL: currentUser.photoURL || "",
        }
      : null,
  }),
};

ensureInitialized();
