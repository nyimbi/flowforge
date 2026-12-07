import AsyncStorage from "@react-native-async-storage/async-storage";
import NetInfo from "@react-native-community/netinfo";
import { useEffect, useState } from "react";
import { Button, FlatList, Text, View } from "react-native";
import { enqueueIn, readQueueFrom } from "@flowforge/mobile/queue";

type Task = { id: string; title: string; state: string; assignee: string | null };

const storage = {
  getItem: (key: string) => AsyncStorage.getItem(key),
  setItem: (key: string, value: string) => AsyncStorage.setItem(key, value),
  removeItem: (key: string) => AsyncStorage.removeItem(key),
};

export default function TasksScreen() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [pending, setPending] = useState(0);
  const [online, setOnline] = useState(true);

  useEffect(() => {
    const unsubscribe = NetInfo.addEventListener((state) => setOnline(Boolean(state.isConnected)));
    return unsubscribe;
  }, []);

  useEffect(() => {
    void (async () => {
      const items = await readQueueFrom(storage);
      setPending(items.length);
    })();
  }, [tasks]);

  const queue = async (kind: "claim" | "complete", taskId: string) => {
    const items = await enqueueIn(storage, { kind, taskId }, Date.now());
    setPending(items.length);
  };

  return (
    <View style={{ flex: 1, padding: 16 }}>
      <Text accessibilityRole="header" style={{ fontSize: 24 }}>FlowForge tasks</Text>
      <Text accessibilityRole="text">{online ? "Online" : "Offline - actions queued"}</Text>
      <Text accessibilityRole="text">{pending} pending action(s)</Text>
      <FlatList
        data={tasks}
        keyExtractor={(item) => item.id}
        renderItem={({ item }) => (
          <View style={{ paddingVertical: 8 }}>
            <Text>{item.title}</Text>
            <Text>{item.state} - {item.assignee ?? "Unassigned"}</Text>
            <Button title="Claim" onPress={() => void queue("claim", item.id)} />
            <Button title="Complete" onPress={() => void queue("complete", item.id)} />
          </View>
        )}
      />
    </View>
  );
}
