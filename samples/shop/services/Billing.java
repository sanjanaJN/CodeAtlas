public class Billing {
  public static void main(String[] args) { charge(); }
  static void charge() { try { new ProcessBuilder("INTEREST").start(); } catch (Exception e) {} }
}
