"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";

import AuthFrame from "@/components/AuthFrame";
import { createClient } from "@/lib/supabase/client";

const confirmationMessage =
  "If an account exists for that email address, we have sent a password-reset link.";

export default function PasswordResetPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setMessage("");

    try {
      const supabase = createClient();
      const redirectTo = new URL(
        "/auth/confirm?next=/password-reset/confirm",
        window.location.origin,
      ).toString();

      await supabase.auth.resetPasswordForEmail(email.trim(), { redirectTo });
    } finally {
      // Keep this response intentionally generic so the screen cannot reveal
      // whether an email address is registered with Verity.
      setMessage(confirmationMessage);
      setLoading(false);
    }
  }

  return (
    <AuthFrame
      eyebrow="Account recovery"
      title="Set a new password."
      description="Enter your account email and we will send a secure link to choose a new password."
    >
      <form className="auth-form" onSubmit={handleRequest}>
        <div className="auth-field">
          <label htmlFor="email">Email address</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            disabled={loading}
          />
        </div>

        <button className="button button--dark" disabled={loading} type="submit">
          {loading ? "Sending reset link..." : "Email reset link"}
        </button>
      </form>

      <p className="auth-message" role="status">
        {message}
      </p>
      <p className="auth-switch">
        Remembered your password? <Link href="/login">Log in</Link>
      </p>
    </AuthFrame>
  );
}
