// Import the functions you need from the SDKs you need
import { initializeApp } from "firebase/app";
import { getAnalytics } from "firebase/analytics";
// TODO: Add SDKs for Firebase products that you want to use
// https://firebase.google.com/docs/web/setup#available-libraries

// Your web app's Firebase configuration
// For Firebase JS SDK v7.20.0 and later, measurementId is optional
const firebaseConfig = {
  apiKey: "1:292573752513:web:43ab48d97e6ea55a10f840",
  authDomain: "scm-news-lk.firebaseapp.com",
  projectId: "scm-news-lk",
  storageBucket: "scm-news-lk.firebasestorage.app",
  messagingSenderId: "292573752513",
  appId: "1:292573752513:web:43ab48d97e6ea55a10f840",
  measurementId: "G-8GCDJWLDW0"
};

// Initialize Firebase
const app = initializeApp(firebaseConfig);
const analytics = getAnalytics(app);
