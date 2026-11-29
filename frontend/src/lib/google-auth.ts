import { createClient } from "@/lib/supabase/client";

/** Begin the Google OAuth hand-off and return only if it could not start. */
export async function continueWithGoogle(): Promise<void> {
  const callbackUrl = new URL("/auth/confirm", window.location.origin);
  callbackUrl.searchParams.set("next", "/dashboard");

  const supabase = createClient();
  const { data, error } = await supabase.auth.signInWithOAuth({
    provider: "google",
    options: {
      redirectTo: callbackUrl.toString(),
      // Make navigation explicit. This avoids depending on the client
      // library's browser-redirect behaviour and keeps errors in the form.
      skipBrowserRedirect: true,
    },
  });

  if (error) {
    throw error;
  }

  if (!data.url) {
    throw new Error(
      "Google sign-in could not be started. Please try again in a moment.",
    );
  }

  window.location.assign(data.url);
}

export function googleSignInErrorMessage(error: unknown): string {
  const message = error instanceof Error ? error.message : "";
  const normalized = message.toLowerCase();

  if (
    normalized.includes("provider") ||
    normalized.includes("google") ||
    normalized.includes("oauth")
  ) {
    return "Google sign-in is not configured yet. Please try again after it has been enabled.";
  }

  return message || "Google sign-in could not be started. Please try again.";
}
