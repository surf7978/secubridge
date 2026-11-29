export function accountEntryState(user, profile, unavailable = false) {
  if (!user) return 'guest';
  if (unavailable) return 'unavailable';
  return profile ? 'returning' : 'new';
}

export function loginEntryRedirect(intent, state) {
  return intent === "login" && state === "returning" ? "/demo" : null;
}
