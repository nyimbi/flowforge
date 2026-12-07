# FlowForge native task app

Expo/React Native client for the human task inbox. It shares the offline
action-queue contract with `js/flowforge-mobile`, using AsyncStorage instead
of localStorage and NetInfo for connectivity.

## Build and submit

```bash
npm install
npx eas build --platform all --profile production
npx eas submit --platform all --profile production
```

`BLOCKED_ON`: Apple Developer account, Google Play developer account,
signing credentials and `EXPO_TOKEN`. Without these inputs no signed store
binary or public store URL can be produced, so this package is source and
build configuration only. The installable PWA in `js/flowforge-mobile` is the
shipped mobile deliverable.
