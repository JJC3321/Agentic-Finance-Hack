import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import CustomerConfirmation from "./BuyerConfirmation";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {new URLSearchParams(location.search).has("confirmation") ? (
      <CustomerConfirmation
        token={new URLSearchParams(location.search).get("confirmation") || ""}
      />
    ) : (
      <App />
    )}
  </React.StrictMode>,
);
