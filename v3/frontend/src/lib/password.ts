import { z } from "zod";

/** The server also rejects common passwords and runs such as 123 or aaaa. */
export const passwordSchema = (minLength: number) =>
  z
    .string()
    .min(minLength, `Use at least ${minLength} characters`)
    .regex(/[A-Z]/, "Add an uppercase letter")
    .regex(/[a-z]/, "Add a lowercase letter")
    .regex(/[0-9]/, "Add a number")
    .regex(/[^A-Za-z0-9\s]/, "Add a symbol, such as ! or #");
