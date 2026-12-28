package coagulate.dragon;

import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.stream.IntStream;
import net.minecraft.core.BlockPos;
import net.minecraft.util.Mth;
import net.minecraft.util.RandomSource;
import net.minecraft.util.Util;
import net.minecraft.world.level.pathfinder.BinaryHeap;
import net.minecraft.world.level.pathfinder.Node;
import net.minecraft.world.level.pathfinder.Path;
import it.unimi.dsi.fastutil.ints.IntArrayList;
import it.unimi.dsi.fastutil.objects.ObjectArrayList;

// The node graph of EnderDragon (findClosestNode, findPath, reconstructPath) on a flat End with the
// vanilla Mth, Node, BinaryHeap and Path classes, the end spikes of a seed and the gateway order.
// The graph code follows EnderDragon line by line; the heightmap is flat.
public class DragonOracle {
   static Node[] nodes = new Node[24];
   static int[] adj = {6146, 8197, 8202, 16404, 32808, 32848, 65696, 131392, 131712, 263424, 526848, 525313, 1581057, 3166214, 2138120, 6373424, 4358208, 12910976, 9044480, 9706496, 15216640, 13688832, 11763712, 8257536};
   static BinaryHeap openSet = new BinaryHeap();

   static void init(int ground) {
      for (int i = 0; i < 24; i++) {
         int yAdjustment = 5;
         int nodeX;
         int nodeZ;
         if (i < 12) {
            nodeX = Mth.floor(60.0F * Mth.cos(2.0F * ((float) -Math.PI + (float) (Math.PI / 12) * i)));
            nodeZ = Mth.floor(60.0F * Mth.sin(2.0F * ((float) -Math.PI + (float) (Math.PI / 12) * i)));
         } else if (i < 20) {
            int multiplier = i - 12;
            nodeX = Mth.floor(40.0F * Mth.cos(2.0F * ((float) -Math.PI + (float) (Math.PI / 8) * multiplier)));
            nodeZ = Mth.floor(40.0F * Mth.sin(2.0F * ((float) -Math.PI + (float) (Math.PI / 8) * multiplier)));
            yAdjustment += 10;
         } else {
            int m = i - 20;
            nodeX = Mth.floor(20.0F * Mth.cos(2.0F * ((float) -Math.PI + (float) (Math.PI / 4) * m)));
            nodeZ = Mth.floor(20.0F * Mth.sin(2.0F * ((float) -Math.PI + (float) (Math.PI / 4) * m)));
         }
         int nodeY = Math.max(73, ground + yAdjustment);
         nodes[i] = new Node(nodeX, nodeY, nodeZ);
      }
   }

   static int closest(double tX, double tY, double tZ, boolean crystals) {
      float closestDist = 10000.0F;
      int closestIndex = 0;
      Node currentPos = new Node(Mth.floor(tX), Mth.floor(tY), Mth.floor(tZ));
      int startIndex = crystals ? 0 : 12;
      for (int i = startIndex; i < 24; i++) {
         float dist = nodes[i].distanceToSqr(currentPos);
         if (dist < closestDist) {
            closestDist = dist;
            closestIndex = i;
         }
      }
      return closestIndex;
   }

   static Path findPath(int startIndex, int endIndex, Node finalNode, boolean crystals) {
      for (int i = 0; i < 24; i++) {
         Node node = nodes[i];
         node.closed = false;
         node.f = 0.0F;
         node.g = 0.0F;
         node.h = 0.0F;
         node.cameFrom = null;
         node.heapIdx = -1;
      }
      Node from = nodes[startIndex];
      Node to = nodes[endIndex];
      from.g = 0.0F;
      from.h = from.distanceTo(to);
      from.f = from.h;
      openSet.clear();
      openSet.insert(from);
      Node closest = from;
      int minimumNodeIndex = crystals ? 0 : 12;
      while (!openSet.isEmpty()) {
         Node openNode = openSet.pop();
         if (openNode.equals(to)) {
            if (finalNode != null) {
               finalNode.cameFrom = to;
               to = finalNode;
            }
            return reconstructPath(from, to);
         }
         if (openNode.distanceTo(to) < closest.distanceTo(to)) {
            closest = openNode;
         }
         openNode.closed = true;
         int xIndex = 0;
         for (int i = 0; i < 24; i++) {
            if (nodes[i] == openNode) {
               xIndex = i;
               break;
            }
         }
         for (int ix = minimumNodeIndex; ix < 24; ix++) {
            if ((adj[xIndex] & 1 << ix) > 0) {
               Node adjacentNode = nodes[ix];
               if (!adjacentNode.closed) {
                  float tentativeGScore = openNode.g + openNode.distanceTo(adjacentNode);
                  if (!adjacentNode.inOpenSet() || tentativeGScore < adjacentNode.g) {
                     adjacentNode.cameFrom = openNode;
                     adjacentNode.g = tentativeGScore;
                     adjacentNode.h = adjacentNode.distanceTo(to);
                     if (adjacentNode.inOpenSet()) {
                        openSet.changeCost(adjacentNode, adjacentNode.g + adjacentNode.h);
                     } else {
                        adjacentNode.f = adjacentNode.g + adjacentNode.h;
                        openSet.insert(adjacentNode);
                     }
                  }
               }
            }
         }
      }
      if (closest == from) {
         return null;
      }
      if (finalNode != null) {
         finalNode.cameFrom = closest;
         closest = finalNode;
      }
      return reconstructPath(from, closest);
   }

   static Path reconstructPath(Node from, Node to) {
      List<Node> list = new ArrayList<>();
      Node node = to;
      list.add(0, to);
      while (node.cameFrom != null) {
         node = node.cameFrom;
         list.add(0, node);
      }
      return new Path(list, new BlockPos(to.x, to.y, to.z), true);
   }

   static String nodeList(Path p) {
      if (p == null) return "null";
      StringBuilder b = new StringBuilder("[");
      for (int i = 0; i < p.getNodeCount(); i++) {
         Node n = p.getNode(i);
         if (i > 0) b.append(',');
         b.append('[').append(n.x).append(',').append(n.y).append(',').append(n.z).append(']');
      }
      return b.append(']').toString();
   }

   public static void main(String[] args) throws Exception {
      try (PrintWriter out = new PrintWriter(args[0])) {
         int ground = 61;
         init(ground);
         StringBuilder b = new StringBuilder("{\"kind\":\"nodes\",\"ground\":" + ground + ",\"nodes\":[");
         for (int i = 0; i < 24; i++) {
            if (i > 0) b.append(',');
            b.append('[').append(nodes[i].x).append(',').append(nodes[i].y).append(',').append(nodes[i].z).append(']');
         }
         out.println(b.append("]}"));
         Random r = new Random(4242);
         for (int k = 0; k < 400; k++) {
            boolean crystals = r.nextBoolean();
            double x = (r.nextDouble() - 0.5) * 200.0;
            double y = 40.0 + r.nextDouble() * 100.0;
            double z = (r.nextDouble() - 0.5) * 200.0;
            out.println("{\"kind\":\"closest\",\"crystals\":" + crystals + ",\"x\":" + x + ",\"y\":" + y + ",\"z\":" + z + ",\"result\":" + closest(x, y, z, crystals) + "}");
         }
         for (int k = 0; k < 600; k++) {
            boolean crystals = r.nextBoolean();
            int s = crystals ? r.nextInt(24) : 12 + r.nextInt(12);
            int e = r.nextInt(24);
            boolean hasFinal = r.nextBoolean();
            int fx = r.nextInt(200) - 100;
            int fy = 50 + r.nextInt(60);
            int fz = r.nextInt(200) - 100;
            Node fin = hasFinal ? new Node(fx, fy, fz) : null;
            Path p = findPath(s, e, fin, crystals);
            out.println("{\"kind\":\"path\",\"crystals\":" + crystals + ",\"start\":" + s + ",\"end\":" + e + ",\"final\":" + (hasFinal ? "[" + fx + "," + fy + "," + fz + "]" : "null") + ",\"nodes\":" + nodeList(p) + "}");
         }
         long[] seeds = {0L, 1L, 42L, -7L, 123456789L, 2401L, -987654321012L};
         for (long seed : seeds) {
            RandomSource random = RandomSource.createThreadLocalInstance(seed);
            long key = random.nextLong() & 65535L;
            IntArrayList sizes = Util.toShuffledList(IntStream.range(0, 10), RandomSource.createThreadLocalInstance(key));
            StringBuilder sb = new StringBuilder("{\"kind\":\"spikes\",\"seed\":" + seed + ",\"spikes\":[");
            for (int i = 0; i < 10; i++) {
               int x = Mth.floor(42.0 * Math.cos(2.0 * (-Math.PI + (Math.PI / 10) * i)));
               int z = Mth.floor(42.0 * Math.sin(2.0 * (-Math.PI + (Math.PI / 10) * i)));
               int size = sizes.getInt(i);
               if (i > 0) sb.append(',');
               sb.append('[').append(x).append(',').append(z).append(',').append(2 + size / 3).append(',').append(76 + size * 3).append(',').append(size == 1 || size == 2 ? 1 : 0).append(']');
            }
            out.println(sb.append("]}"));
            ObjectArrayList<Integer> gateways = new ObjectArrayList<>();
            for (int i = 0; i < 20; i++) gateways.add(i);
            Util.shuffle(gateways, RandomSource.createThreadLocalInstance(seed));
            StringBuilder gb = new StringBuilder("{\"kind\":\"gateways\",\"seed\":" + seed + ",\"list\":[");
            for (int i = 0; i < 20; i++) {
               if (i > 0) gb.append(',');
               int g = gateways.get(i);
               int x = Mth.floor(96.0 * Math.cos(2.0 * (-Math.PI + (Math.PI / 20) * g)));
               int z = Mth.floor(96.0 * Math.sin(2.0 * (-Math.PI + (Math.PI / 20) * g)));
               gb.append('[').append(g).append(',').append(x).append(',').append(z).append(']');
            }
            out.println(gb.append("]}"));
         }
      }
   }
}
