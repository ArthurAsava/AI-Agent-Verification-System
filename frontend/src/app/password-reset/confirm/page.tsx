"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import AuthFrame from "@/components/AuthFrame";
import { createClient } from "@/lib/supabase/client";

export default function PasswordResetConfirmPage() {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [confirmPasswordVisible, setConfirmPasswordVisible] = useState(false);
  const [checkingSession, setCheckingSession] = useState(true);
  const [canResetPassword, setCanResetPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const supabase = createClient();
    let mounted = true;

    async function checkRecoverySession() {
      const {
        data: { session },
      } = await supabase.auth.getSession();

      if (mounted) {
        setCanResetPassword(Boolean(session));
        setCheckingSession(false);
      }
    }

    void checkRecoverySession();

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === "PASSWORD_RECOVERY" || session) {
        setCanResetPassword(Boolean(session));
        setCheckingSession(false);
      }
    });

    return () => {
      mounted = false;
      subscription.unsubscribe();
    };
  }, []);

  async function handlePasswordReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");
    setSuccessMessage("");

    if (password.length < 12) {
      setErrorMessage("Choose a password with at least 12 characters.");
      return;
    }

    if (password !== confirmPassword) {
      setErrorMessage("Your passwords do not match.");
      return;
    }

    setLoading(true);

    try {
      const supabase = createClient();
      const { error } = await supabase.auth.updateUser({ password });

      if (error) {
        setErrorMessage(
          "We could not update your password. Request a fresh reset link and try again.",
        );
        return;
      }

      setSuccessMessage("Your password has been updated. You can now log in.");
      await supabase.auth.signOut({ scope: "local" });
      window.setTimeout(() => router.replace("/login"), 1400);
    } catch {
      setErrorMessage(
        "We could not update your password. Request a fresh reset link and try again.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthFrame
      eyebrow="Account recovery"
      title="Choose a new password."
      description="Use a strong password you have not used for another account."
    >
      {checkingSession ? (
        <p className="auth-message" role="status">
          Checking your secure reset link...
        </p>
      ) : canResetPassword ? (
        <form className="auth-form" onSubmit={handlePasswordReset}>
          <div className="auth-field">
            <label htmlFor="password">New password</label>
            <div className="password-input">
              <input
                id="password"
                type={passwordVisible ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={12}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={loading}
              />
              <button
                className="password-input__toggle"
                type="button"
                aria-label={passwordVisible ? "Hide password" : "Show password"}
                aria-pressed={passwordVisible}
                onClick={() => setPasswordVisible((visible) => !visible)}
                disabled={loading}
              >
                {passwordVisible ? "Hide" : "Show"}
              </button>
            </div>
          </div>

          <div className="auth-field">
            <label htmlFor="confirm-password">Confirm new password</label>
            <div className="password-input">
              <input
                id="confirm-password"
                type={confirmPasswordVisible ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={12}
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                disabled={loading}
              />
              <button
                className="password-input__toggle"
                type="button"
                aria-label={
                  confirmPasswordVisible
                    ? "Hide confirmed password"
                    : "Show confirmed password"
                }
                aria-pressed={confirmPasswordVisible}
                onClick={() =>
                  setConfirmPasswordVisible((visible) => !visible)
                }
                disabled={loading}
              >
                {confirmPasswordVisible ? "Hide" : "Show"}
              </button>
            </div>
          </div>

          <button className="button button--dark" disabled={loading} type="submit">
            {loading ? "Updating password..." : "Update password"}
          </button>

          <p
            className={`auth-message${errorMessage ? " auth-message--error" : ""}`}
            role={errorMessage ? "alert" : "status"}
          >
            {errorMessage || successMessage}
          </p>
        </form>
      ) : (
        <>
          <p className="auth-message auth-message--error" role="alert">
            This reset link is incomplete or has expired. Request a new one to continue.
          </p>
          <p className="auth-switch">
            <Link href="/password-reset">Request a new reset link</Link>
          </p>
        </>
      )}
    </AuthFrame>
  );
}
