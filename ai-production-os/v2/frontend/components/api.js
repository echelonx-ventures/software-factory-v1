
export const API = "http://127.0.0.1:8001";

export function token(){

  if(typeof window === "undefined") return "";

  return localStorage.getItem("token") || "";

}

