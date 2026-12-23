import axios from "axios";

export const API = import.meta.env.VITE_API_URL || "http://localhost:8000";
const KEY_NAME = "pipelineai_key";

export const getKey = () => localStorage.getItem(KEY_NAME) || "";
export const setKey = (k: string) => localStorage.setItem(KEY_NAME, k);
export const clearKey = () => localStorage.removeItem(KEY_NAME);

export const api = axios.create({ baseURL: API });

// Every request carries the password you typed on the login screen.
api.interceptors.request.use(config => {
  config.headers["X-API-Key"] = getKey();
  return config;
});

// Wrong password -> forget it and show the login screen again.
api.interceptors.response.use(
  r => r,
  err => {
    if (err.response?.status === 401) {
      clearKey();
      window.dispatchEvent(new Event("pipelineai-logout"));
    }
    return Promise.reject(err);
  }
);
