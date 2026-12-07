import AsyncStorage from "@react-native-async-storage/async-storage";
import NetInfo from "@react-native-community/netinfo";
import { useEffect, useState } from "react";
import { Button, FlatList, Text, View } from "react-native";

type Task = { id: string; title: string; state: string; assignee: string | null };

const QUEUE_KEY = "flowforge.mobile.queue.v1";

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
      const raw = await AsyncStorage.getItem(QUEUE_KEY);
      setPending(raw ? JSON.parse(raw).length : 0);
    })();
  }, [tasks]);

  const queue = async (kind: "claim" | "complete", taskId: string) => {
    const raw = await AsyncStorage.getItem(QUEUE_KEY);
    const items = raw ? JSON.parse(raw) : [];
    items.push({ id: `${Date.now()}-${taskId}`, kind, taskId, payload: {}, createdAt: Date.now() });
    await AsyncStorage.setItem(QUEUE_KEY, JSON.stringify(items));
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
