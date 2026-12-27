import { z } from "zod";

/** The server also rejects common passwords and runs such as 123 or aaaa. */
export const passwordSchema = z
  .string()
  .min(12, "Use at least 12 characters")
  .regex(/[A-Z]/, "Add an uppercase letter")
  .regex(/[a-z]/, "Add a lowercase letter")
  .regex(/[0-9]/, "Add a number")
  .regex(/[^A-Za-z0-9\s]/, "Add a symbol, such as ! or #");
