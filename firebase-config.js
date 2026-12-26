// firebase-config.js — настройки Firebase для checklist.html
// Файл лежит в корне репозитория (рядом с checklist.html).
// Замените каждое ВСТАВЬТЕ_... значением из консоли Firebase:
// https://console.firebase.google.com/project/scm-news-lk/settings/general → Your apps

import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-app.js';
import { getAuth, onAuthStateChanged, signOut } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-auth.js';
import { getFirestore } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-firestore.js';

const firebaseConfig = {
  apiKey: 'ВСТАВЬТЕ_apiKey',
  authDomain: 'ВСТАВЬТЕ_authDomain',
  projectId: 'ВСТАВЬТЕ_projectId',
  storageBucket: 'ВСТАВЬТЕ_storageBucket',
  messagingSenderId: 'ВСТАВЬТЕ_messagingSenderId',
  appId: 'ВСТАВЬТЕ_appId'
};

const app = initializeApp(firebaseConfig);

// Эти имена нужны checklist.html (строка 56)
export const auth = getAuth(app);
export const db = getFirestore(app);
export { onAuthStateChanged, signOut };
