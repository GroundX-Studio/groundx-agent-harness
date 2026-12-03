#!/usr/bin/env node
/** Return bounded applicability context for either fixed harness identity; ignore invalid input. */
let event;
try {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  event = JSON.parse(input);
} catch {
  process.exit(0);
}
const harness = process.argv[2];
if (event?.hook_event_name !== "UserPromptSubmit" ||
    !["GroundX Studio Harness", "GroundX Agent Harness"].includes(harness)) process.exit(0);
process.stdout.write(JSON.stringify({
  hookSpecificOutput: {
    hookEventName: "UserPromptSubmit",
    additionalContext: `Consider whether ${harness} guidance applies to this interaction. Use only the relevant skill when applicable, reusing guidance already loaded. Otherwise proceed normally. Keep this check silent and within the user’s task.`,
  },
}));
