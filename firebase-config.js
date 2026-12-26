// firebase-config.js — настройки Firebase для checklist.html
// Файл лежит в корне репозитория (рядом с checklist.html).
// Значения взяты из консоли Firebase (проект scm-news-lk). Менять только при смене приложения.

import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-app.js';
import { getAuth, onAuthStateChanged, signOut } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-auth.js';
import { getFirestore } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-firestore.js';

const firebaseConfig = {
  apiKey: "AIzaSyBvvUU8FgHXW1FuN-0s9kZkYvXxbcYAC8Y",
  authDomain: "scm-news-lk.firebaseapp.com",
  projectId: "scm-news-lk",
  storageBucket: "scm-news-lk.firebasestorage.app",
  messagingSenderId: "292573752513",
  appId: "1:292573752513:web:43ab48d97e6ea55a10f840",
  measurementId: "G-8GCDJWLDW0"
};

const app = initializeApp(firebaseConfig);

// Эти имена нужны checklist.html (строка 56)
export const auth = getAuth(app);
export const db = getFirestore(app);
export { onAuthStateChanged, signOut };
